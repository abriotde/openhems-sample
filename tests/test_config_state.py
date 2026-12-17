"""
Test detection of a configuration modified since startup.
"""
import tempfile
import unittest
from pathlib import Path
from openhems.modules.web.config_state import config_fingerprint, is_restart_needed


class TestConfigState(unittest.TestCase):
    """is_restart_needed() with a real file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory() # pylint: disable=consider-using-with
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "openhems.yaml"
        self.path.write_text("server:\n  port: 8000\n", encoding="utf-8")
        paths = [str(self.path)]
        self.session = {"paths": paths, "config_fingerprint": config_fingerprint(paths)}

    def check(self, text, expected):
        """Write text in the configuration, and check if a restart is needed."""
        self.path.write_text(text, encoding="utf-8")
        self.assertEqual(is_restart_needed(self.session), expected)

    def test_unchanged(self):
        """No message at startup."""
        self.assertFalse(is_restart_needed(self.session))

    def test_modified(self):
        """A new value needs a restart, until it is reverted."""
        self.check("server:\n  port: 8001\n", True)
        self.check("server:\n  port: 8000\n", False)

    def test_comment(self):
        """A comment changes nothing."""
        self.check("# Hello\nserver:\n  port: 8000\n", False)

    def test_invalid(self):
        """A broken file is a modification."""
        self.check("server: [", True)

    def test_deleted(self):
        """A removed file is a modification."""
        self.path.unlink()
        self.assertTrue(is_restart_needed(self.session))


if __name__ == '__main__':
    unittest.main()
