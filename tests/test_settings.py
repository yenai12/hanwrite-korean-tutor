import unittest
from pathlib import Path
from unittest.mock import patch

from settings import DEFAULT_MODEL, ServerSettings, load_server_settings


class ServerSettingsTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": "", "GEMINI_MODEL": ""})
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


if __name__ == "__main__":
    unittest.main()
