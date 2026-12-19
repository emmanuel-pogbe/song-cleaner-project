import unittest
from pathlib import Path

from song_cleaner.config import ConfigError, load_config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.environment = {
            "FLASK_SECRET_KEY": "s" * 32,
            "USERS_DB_PATH": "Users.db",
            "SONGS_DB_PATH": "Songs.db",
            "SONGWORDS_DB_PATH": "SongWords.db",
            "ADMIN_USERNAME": "Admin2026",
            "ADMIN_INITIAL_PASSWORD": "pass",
        }

    def test_accepts_alphanumeric_admin_credentials_with_four_character_minimum(self):
        config = load_config(self.environment)
        self.assertEqual(config["ADMIN_USERNAME"], "Admin2026")
        self.assertEqual(config["ADMIN_INITIAL_PASSWORD"], "pass")
        self.assertEqual(config["SIGNUP_SECRET_CODE"], "")

    def test_loads_optional_signup_secret_code(self):
        environment = {**self.environment, "SIGNUP_SECRET_CODE": "private-code"}
        self.assertEqual(load_config(environment)["SIGNUP_SECRET_CODE"], "private-code")

    def test_loads_optional_song_classification_path(self):
        path = "data/songclassification.db"
        environment = {**self.environment, "SONGCLASSIFICATION_DB_PATH": path}
        self.assertEqual(
            load_config(environment)["SONGCLASSIFICATION_DB_PATH"],
            str(Path(path).resolve()),
        )

    def test_rejects_short_or_non_alphanumeric_admin_username(self):
        for username in ("abc", "Admin-2026"):
            with self.subTest(username=username):
                environment = {**self.environment, "ADMIN_USERNAME": username}
                with self.assertRaises(ConfigError):
                    load_config(environment)

    def test_rejects_admin_password_shorter_than_four_characters(self):
        environment = {**self.environment, "ADMIN_INITIAL_PASSWORD": "abc"}
        with self.assertRaises(ConfigError):
            load_config(environment)

    def test_accepts_legacy_admin_login_environment_variable(self):
        environment = {
            key: value
            for key, value in self.environment.items()
            if key != "ADMIN_USERNAME"
        }
        environment["ADMIN_LOGIN_NUMBER"] = "900000"
        config = load_config(environment)
        self.assertEqual(config["ADMIN_USERNAME"], "900000")


if __name__ == "__main__":
    unittest.main()
