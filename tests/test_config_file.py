"""
Test the atomic save of the configuration file.
"""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openhems.modules.web.assistant.config_file import save_config

OLD = "server:\n  port: 8000\n"
NEW = "server:\n  port: 8001\n"


@patch("openhems.modules.web.assistant.config_file.validate_config")
class TestSaveConfig(unittest.TestCase):
    """save_config() on a real file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory() # pylint: disable=consider-using-with
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "openhems.yaml"
        self.path.write_text(OLD, encoding="utf-8")

    def test_save(self, _):
        """The file is replaced, and no temporary file is left."""
        save_config(NEW, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), NEW)
        self.assertEqual(os.listdir(self.dir), ["openhems.yaml"])

    def test_new_file(self, _):
        """The file doesn't need to exist."""
        self.path.unlink()
        save_config(NEW, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), NEW)

    def test_failure_before_replace(self, _):
        """If it fails before the end, the previous file is intact."""
        with patch("os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                save_config(NEW, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), OLD)
        self.assertEqual(os.listdir(self.dir), ["openhems.yaml"])

    def test_failure_of_replace(self, _):
        """If the replacement fails, the previous file is intact."""
        with patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                save_config(NEW, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), OLD)
        self.assertEqual(os.listdir(self.dir), ["openhems.yaml"])

    def test_permissions_kept(self, _):
        """The new file has the permissions of the previous one."""
        self.path.chmod(0o640)
        save_config(NEW, self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)

    def test_symlink_kept(self, _):
        """A symlinked configuration stays a symlink, its target is updated."""
        link = self.dir / "link.yaml"
        link.symlink_to(self.path)
        save_config(NEW, link)
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.path.read_text(encoding="utf-8"), NEW)


if __name__ == '__main__':
    unittest.main()
