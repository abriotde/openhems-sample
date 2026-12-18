"""
Test that secrets of the configuration can't be read or redirected from the web interface.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import yaml
from streamlit.testing.v1 import AppTest
from openhems.modules.web.config_secrets import (
    MASK, mask_text, unmask, SecretProtectionException
)

TOKEN = "the-real-private-token"
URL = "http://192.168.1.10:8123/api"
CONF = f"""# My house
api:
  url: {URL}
  long_lived_token: {TOKEN}
network:
  nodes: [] # nothing yet
"""


class TestMask(unittest.TestCase):
    """What is sent to the browser."""

    def test_masked_with_comments_kept(self):
        """Only the value changes."""
        self.assertEqual(mask_text(CONF), CONF.replace(TOKEN, MASK))

    def test_unusual_syntaxes(self):
        """Flow style, quotes, multi-line, password, copy in a comment."""
        for text in [
                f"api: {{url: x, long_lived_token: {TOKEN}}}",
                f"api:\n  long_lived_token: '{TOKEN}'",
                f"api:\n  long_lived_token: >-\n    {TOKEN}\n",
                f"api:\n  password: {TOKEN}",
                f"# token is {TOKEN}\napi:\n  long_lived_token: {TOKEN}",
                f"api:\n  long_lived_token: {TOKEN}\n  broken: [",
        ]:
            with self.subTest(text=text):
                self.assertNotIn(TOKEN, mask_text(text))

    def test_empty_stays_empty(self):
        """The user must see that there is no token."""
        text = 'api:\n  long_lived_token: ""\n'
        self.assertEqual(mask_text(text), text)


class TestUnmask(unittest.TestCase):
    """What is saved from what the browser sends."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory() # pylint: disable=consider-using-with
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name) / "openhems.yaml"
        self.main.write_text(CONF, encoding="utf-8")
        self.secret = Path(tmp.name) / "openhems.secret.yaml"
        self.paths = [self.main]
        self.shown = mask_text(CONF)

    def save(self, text):
        """What would be saved."""
        return yaml.safe_load(unmask(text, self.paths, self.main))

    def test_untouched(self):
        """Saving what was displayed changes nothing."""
        self.assertEqual(yaml.safe_load(unmask(self.shown, self.paths, self.main)),
            yaml.safe_load(CONF))
        self.assertIn("# My house", unmask(self.shown, self.paths, self.main))

    def test_new_token(self):
        """The token can be replaced."""
        saved = self.save(self.shown.replace(MASK, "a-new-token"))
        self.assertEqual(saved["api"]["long_lived_token"], "a-new-token")

    def test_redirect(self):
        """Changing the url must not send the stored token to the new server."""
        with self.assertRaisesRegex(SecretProtectionException, "saisissez à nouveau"):
            self.save(self.shown.replace(URL, "http://evil.example.org"))

    def test_redirect_by_removing_url(self):
        """Without url, the default one is used: it's a change too."""
        with self.assertRaises(SecretProtectionException):
            self.save(self.shown.replace(f"  url: {URL}\n", ""))

    def test_redirect_by_certificate(self):
        """Trusting an other certificate needs the token too."""
        with self.assertRaises(SecretProtectionException):
            self.save(self.shown.replace("api:\n", "api:\n  ssl_certificate: /tmp/evil.pem\n"))

    def test_new_url_with_token(self):
        """Moving to an other server is possible, with the token."""
        saved = self.save(self.shown.replace(URL, "http://new:8123/api").replace(MASK, "typed"))
        self.assertEqual(saved["api"], {"url": "http://new:8123/api", "long_lived_token": "typed"})

    def test_mask_elsewhere(self):
        """The secret can't be copied in a visible field."""
        with self.assertRaises(SecretProtectionException):
            self.save(self.shown + f"localization:\n  timeZone: {MASK}\n")

    def test_alias(self):
        """Nor with a YAML alias."""
        text = self.shown.replace(MASK, f"&t {MASK}") + "localization:\n  timeZone: *t\n"
        with self.assertRaises(SecretProtectionException):
            self.save(text)

    def test_token_in_secret_file(self):
        """A token from the secret file is not copied in the main file."""
        self.main.write_text(f"api:\n  url: {URL}\n", encoding="utf-8")
        self.secret.write_text(f"api:\n  long_lived_token: {TOKEN}\n", encoding="utf-8")
        self.paths = [self.main, self.secret]
        saved = self.save(f"api:\n  url: {URL}\n  long_lived_token: {MASK}\n")
        self.assertEqual(saved, {"api": {"url": URL}})

    def test_redirect_with_token_in_secret_file(self):
        """The secret file overrides what is typed: the url can't be changed."""
        self.secret.write_text(f"api:\n  long_lived_token: {TOKEN}\n", encoding="utf-8")
        self.paths = [self.main, self.secret]
        with self.assertRaisesRegex(SecretProtectionException, "fichier de secrets"):
            self.save("api:\n  url: http://evil.example.org\n  long_lived_token: typed\n")


class TestConfigurationPage(unittest.TestCase):
    """The real page: nothing secret is given to the editor, nor written elsewhere."""

    def test_editor_never_gets_the_token(self):
        """Both when the file is displayed and when the merged configuration is."""
        for merged in (False, True):
            with self.subTest(merged=merged), tempfile.TemporaryDirectory() as tmp:
                main = Path(tmp) / "openhems.yaml"
                main.write_text(CONF.replace("nodes: []",
                    "nodes: [{id: a, class: switch}]"), encoding="utf-8")
                received = []
                def editor(text, received=received, **_):
                    received.append(text)
                configurator = unittest.mock.MagicMock()
                configurator.retrieve_yaml_config.return_value = \
                    yaml.safe_load(main.read_text()) | ({"server": {"port": 1}} if merged else {})
                page = Path(__file__).parents[1] / \
                    "src/openhems/modules/web/pages/02_Configuration.py"
                with patch("streamlit_monaco_yaml.monaco_editor", editor):
                    app = AppTest.from_file(str(page), default_timeout=30)
                    app.session_state.configurator = configurator
                    app.session_state.configurator_path = main
                    app.session_state.conf_has_updated_running = False
                    app.run()
                self.assertFalse(app.exception)
                self.assertTrue(received)
                self.assertIn(MASK, received[-1])
                self.assertNotIn(TOKEN, received[-1])
                self.assertEqual([p.name for p in Path(tmp).iterdir()], ["openhems.yaml"])


if __name__ == '__main__':
    unittest.main()
