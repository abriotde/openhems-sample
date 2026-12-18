"""
Test the diagnostic zip, mainly that it contains no secret.
"""
import io
import tempfile
import time
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock
from openhems.modules.persistence import SqliteRepository, EventDB, EventType
from openhems.modules.util import ConfigurationManager
from openhems.modules.web.diagnostic import build_diagnostic

TOKEN = "my-very-private-token-123456"
JWT = "eyJhbGciOi.eyJpc3MiOi.c2lnbmF0dXJl"


class TestDiagnostic(unittest.TestCase):
    """build_diagnostic() on real files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory() # pylint: disable=consider-using-with
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.conf = self.dir / "openhems.yaml"
        self.conf.write_text(f"""
api:
  url: http://my-house.example.org:8123/api
  long_lived_token: {TOKEN}
localization:
  latitude: 47.123456
server:
  loopDelay: 45
network:
  nodes:
    - class: switch
      id: washer
      isOn: switch.washer
      unknownKey: unknown-private-value
""", encoding="utf-8")
        secret = self.dir / "openhems.secret.yaml"
        secret.write_text("api:\n  password: hunter2-secret\n", encoding="utf-8")
        self.log = self.dir / "openhems.log"
        self.log.write_text(f"""INFO : started
ERROR : key='x' is not valid in {{'api.long_lived_token': '{TOKEN}'}}
DEBUG : Authorization: Bearer some-other-bearer
DEBUG : old token was {JWT}
DEBUG : password hunter2-secret, position 47.123456, mail someone@example.org
""", encoding="utf-8")
        repo = SqliteRepository(str(self.dir / "openhems.sqlite3"))
        repo.save_event(EventDB(None, datetime.fromtimestamp(int(time.time())),
            EventType.SWITCH_ON, "washer", "on", "offpeak", f"because {TOKEN}"))
        repo.commit()
        repo.close()
        self.session = {"log_path": str(self.log),
            "paths": [str(ConfigurationManager.DEFAULT_PATH), str(self.conf), str(secret)]}
        self.client = MagicMock()
        self.client.send_request.return_value = {"washer": {"mode": "cycle"}}

    def build(self):
        """Files of the zip, as {name: text}."""
        data = build_diagnostic(self.session, self.client)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {n: archive.read(n).decode("utf-8") for n in archive.namelist()}

    def test_no_secret(self):
        """Nothing private in any file."""
        everything = "\n".join(self.build().values())
        for secret in [TOKEN, JWT, "hunter2-secret", "some-other-bearer", "my-house.example.org",
                "47.123456", "someone@example.org", "unknown-private-value"]:
            self.assertNotIn(secret, everything)

    def test_useful_content(self):
        """What is needed to help is there."""
        files = self.build()
        self.assertEqual(set(files), {"info.json", "config.yaml", "programs.json",
            "history.json", "logs/openhems.log"})
        self.assertIn("switch.washer", files["config.yaml"])
        self.assertIn("loopDelay: 45", files["config.yaml"])
        self.assertIn('"mode": "cycle"', files["programs.json"])
        self.assertIn('"device": "washer"', files["history.json"])
        self.assertIn("INFO : started", files["logs/openhems.log"])

    def test_secret_file_not_included(self):
        """The secret file is not even listed."""
        self.assertNotIn("openhems.secret.yaml", self.build()["config.yaml"])

    def test_core_down(self):
        """Still a diagnostic when the core doesn't answer."""
        self.client.send_request.return_value = None
        self.assertIn("doesn't answer", self.build()["programs.json"])

    def test_invalid_yaml(self):
        """A broken configuration is reported without being quoted."""
        self.conf.write_text("api:\n  long_lived_token: [unclosed-private\n", encoding="utf-8")
        files = self.build()
        self.assertIn("Invalid YAML", files["config.yaml"])
        self.assertNotIn("unclosed-private", files["config.yaml"])

    def test_no_log_file(self):
        """In docker there is no log file."""
        self.session["log_path"] = None
        self.assertIn("logs/README.txt", self.build())


if __name__ == '__main__':
    unittest.main()
