import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from settings import (
    DEFAULT_DEEPSEEK_MODEL,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_MODEL,
    DEFAULT_QWEN_MODEL,
    DEEPSEEK_PRIORITY_CHAIN,
    MODEL_PRIORITY_CHAIN,
    QWEN_PRIORITY_CHAIN,
    ServerSettings,
    load_server_settings,
    resolve_deepseek_model_name,
    resolve_model_name,
    resolve_qwen_model_name,
    resolve_thinking_level,
)


class ServerSettingsTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(
            "os.environ",
            {
                "DEEPSEEK_API_KEY": "",
                "DEEPSEEK_MODEL": "",
                "GEMINI_API_KEY": "",
                "GOOGLE_API_KEY": "",
                "GEMINI_MODEL": "",
                "GEMINI_THINKING_LEVEL": "",
                "GROQ_API_KEY": "",
                "GROQ_MODEL": "",
            },
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.env_file = Path("unused-test.env")

    def test_owner_dotenv_takes_priority_over_environment_and_cloud_secrets(self):
        with patch("settings.dotenv_values", return_value={"GEMINI_API_KEY": " local-secret ", "GEMINI_MODEL": "local-model"}), \
             patch.dict("os.environ", {"GEMINI_API_KEY": "environment-secret"}):
            settings = load_server_settings(self.env_file, {"GEMINI_API_KEY": "cloud-secret"})
        self.assertEqual(settings.api_key, "local-secret")
        self.assertEqual(settings.model, "local-model")

    def test_environment_is_used_when_local_file_has_no_key(self):
        with patch("settings.dotenv_values", return_value={}), \
             patch.dict("os.environ", {"GEMINI_API_KEY": "owner-environment-secret"}):
            settings = load_server_settings(self.env_file, {"GEMINI_API_KEY": "cloud-secret"})
        self.assertEqual(settings.api_key, "owner-environment-secret")

    def test_streamlit_secrets_work_across_independent_settings_loads(self):
        cloud = {"GEMINI_API_KEY": "owner-cloud-secret", "GEMINI_MODEL": "cloud-model"}
        with patch("settings.dotenv_values", return_value={}):
            first = load_server_settings(self.env_file, cloud)
            after_restart = load_server_settings(self.env_file, cloud)
        self.assertEqual(first, after_restart)
        self.assertEqual(first.api_key, cloud["GEMINI_API_KEY"])
        self.assertEqual(first.model, "cloud-model")

    def test_missing_or_invalid_secret_configuration_does_not_disclose_error(self):
        class InvalidSecrets:
            def get(self, name):
                raise ValueError("invalid TOML containing owner-secret")

        with patch("settings.dotenv_values", side_effect=OSError("private configuration")):
            settings = load_server_settings(self.env_file, InvalidSecrets())
        self.assertEqual(settings.api_key, "")
        self.assertEqual(settings.model, DEFAULT_MODEL)
        self.assertNotIn("owner-secret", repr(settings))

    def test_google_api_key_alias_is_server_configuration(self):
        with patch("settings.dotenv_values", return_value={}), \
             patch.dict("os.environ", {"GOOGLE_API_KEY": "owner-google-secret"}):
            settings = load_server_settings(self.env_file)
        self.assertEqual(settings.api_key, "owner-google-secret")

    def test_settings_representation_never_includes_api_key(self):
        settings = ServerSettings(api_key="hidden-owner-key")
        self.assertNotIn("hidden-owner-key", repr(settings))
        self.assertNotIn("hidden-owner-key", str(settings))

    def test_legacy_model_in_streamlit_secrets_migrates_without_changing_key(self):
        for old_model in ("gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4.0-hydrogen", "gemini-4-hydrogen-low"):
            with self.subTest(model=old_model), patch("settings.dotenv_values", return_value={}):
                settings = load_server_settings(self.env_file, {"GEMINI_API_KEY": "owner-cloud-secret",
                                                               "GEMINI_MODEL": old_model})
            self.assertEqual(settings.api_key, "owner-cloud-secret")
            self.assertEqual(settings.model, DEFAULT_MODEL)
            self.assertEqual(settings.model, "gemini-4-hydrogen")
            self.assertEqual(settings.thinking_level, "LOW")

    def test_legacy_model_in_dotenv_and_environment_also_migrates(self):
        for source in ("dotenv", "environment"):
            for old_model in ("gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash"):
                with self.subTest(source=source, model=old_model):
                    local = {"GEMINI_MODEL": f"models/{old_model}"} if source == "dotenv" else {}
                    environment = {"GEMINI_MODEL": old_model} if source == "environment" else {}
                    with patch("settings.dotenv_values", return_value=local), patch.dict("os.environ", environment):
                        self.assertEqual(load_server_settings(self.env_file).model, "gemini-4-hydrogen")

    def test_custom_model_selection_is_preserved_and_model_prefix_is_supported(self):
        self.assertEqual(resolve_model_name(" models/gemini-4-hydrogen "), "gemini-4-hydrogen")
        self.assertEqual(resolve_model_name("custom-model"), "custom-model")
        self.assertEqual(resolve_thinking_level("low"), "LOW")
        self.assertEqual(resolve_thinking_level("invalid"), DEFAULT_GEMINI_THINKING_LEVEL)

    def test_dotenv_google_api_key_beats_environment_and_cloud_gemini_api_key(self):
        with patch("settings.dotenv_values", return_value={"GOOGLE_API_KEY": "dotenv-google-secret"}), \
             patch.dict("os.environ", {"GEMINI_API_KEY": "env-gemini-secret"}):
            settings = load_server_settings(self.env_file, {"GEMINI_API_KEY": "cloud-gemini-secret"})
        self.assertEqual(settings.api_key, "dotenv-google-secret")

    def test_resolve_model_name_handles_empty_and_case_insensitive_models_prefix(self):
        self.assertEqual(resolve_model_name("models/ "), DEFAULT_MODEL)
        self.assertEqual(resolve_model_name("MODELS/"), DEFAULT_MODEL)
        self.assertEqual(resolve_model_name("Models/gemini-2.5-flash"), DEFAULT_MODEL)
        self.assertEqual(resolve_model_name("MODELS/GEMINI-3.8-FLASH"), DEFAULT_MODEL)
        self.assertEqual(resolve_model_name("Models/custom-model"), "custom-model")

    def test_dotenv_with_utf8_bom_loads_keys_and_model(self):
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("\ufeffGEMINI_API_KEY=bom-secret\nGEMINI_MODEL=Models/gemini-2.5-flash\n", encoding="utf-8")
            settings = load_server_settings(env_path)
        self.assertEqual(settings.api_key, "bom-secret")
        self.assertEqual(settings.model, DEFAULT_MODEL)

    def test_priority_chain_order_matches_configured_tiers(self):
        self.assertEqual(
            MODEL_PRIORITY_CHAIN,
            ("gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"),
        )
        self.assertEqual(DEFAULT_GEMINI_THINKING_LEVEL, "LOW")
        self.assertEqual(
            QWEN_PRIORITY_CHAIN,
            ("qwen/qwen3.8-27b", "qwen/qwen3-32b"),
        )
        self.assertEqual(resolve_qwen_model_name("  "), DEFAULT_QWEN_MODEL)
        self.assertEqual(resolve_qwen_model_name(" qwen/qwen3-32b "), "qwen/qwen3-32b")

    def test_groq_qwen_settings_respect_priority_and_never_leak_key(self):
        with patch("settings.dotenv_values", return_value={"GROQ_API_KEY": " groq-local ", "GROQ_MODEL": "qwen/qwen3-32b"}), \
             patch.dict("os.environ", {"GROQ_API_KEY": "groq-env"}):
            settings = load_server_settings(self.env_file, {"GROQ_API_KEY": "groq-cloud"})
        self.assertEqual(settings.groq_api_key, "groq-local")
        self.assertEqual(settings.groq_model, "qwen/qwen3-32b")
        self.assertTrue(settings.has_api_key)
        self.assertNotIn("groq-local", repr(settings))
        self.assertNotIn("groq-local", str(settings))
        self.assertFalse(ServerSettings().has_api_key)

    def test_deepseek_flash_settings_and_aliases_never_leak_key(self):
        self.assertEqual(DEFAULT_DEEPSEEK_MODEL, "deepseek-flash")
        self.assertEqual(DEEPSEEK_PRIORITY_CHAIN, ("deepseek-flash",))
        for raw_name in ("  ", "deepseek-v4.1-flash", "deepseek/deepseek-flash", "deepseek/deepseek-v4.1-flash", "deepseek flash"):
            with self.subTest(raw_name=raw_name):
                self.assertEqual(resolve_deepseek_model_name(raw_name), "deepseek-flash")
        self.assertEqual(resolve_deepseek_model_name(" deepseek-chat "), "deepseek-chat")
        with patch("settings.dotenv_values", return_value={"DEEPSEEK_API_KEY": " ds-local ", "DEEPSEEK_MODEL": "deepseek-v4.1-flash"}), \
             patch.dict("os.environ", {"DEEPSEEK_API_KEY": "ds-env"}):
            settings = load_server_settings(self.env_file, {"DEEPSEEK_API_KEY": "ds-cloud"})
        self.assertEqual(settings.deepseek_api_key, "ds-local")
        self.assertEqual(settings.deepseek_model, "deepseek-flash")
        self.assertTrue(settings.has_api_key)
        self.assertNotIn("ds-local", repr(settings))
        self.assertNotIn("ds-local", str(settings))


if __name__ == "__main__":
    unittest.main()
