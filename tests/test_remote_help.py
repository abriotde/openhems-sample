"""
Test the remote help (NetBird), with a fake netbird command.
"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from openhems.modules.web import remote_help
from openhems.modules.web.remote_help import RemoteHelp, RemoteHelpException


@patch.dict(os.environ, {"OPENHEMS_VPN": "1"})
class TestRemoteHelp(unittest.TestCase):
    """RemoteHelp with _netbird() replaced."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory() # pylint: disable=consider-using-with
        self.addCleanup(tmp.cleanup)
        self.help = RemoteHelp(tmp.name)
        self.status = "Idle"
        self.calls = []
        self.fail = set()
        self.key_read = None
        patcher = patch.object(remote_help, "_netbird", self.netbird)
        patcher.start()
        self.addCleanup(patcher.stop)

    def netbird(self, *args):
        """Fake netbird command."""
        if args[0] == "status":
            return json.dumps({"daemonStatus": self.status})
        self.calls.append(args)
        if "--setup-key-file" in args:
            self.key_read = Path(args[-1]).read_text(encoding="utf-8")
        if args[0] == "up":
            # The deadline must be saved before connecting.
            self.assertTrue(self.help.state_file.is_file())
        if args[0] in self.fail:
            raise RemoteHelpException("boom")
        return ""

    def session(self, expires_in):
        """Simulate a session which ends in 'expires_in' seconds."""
        self.help.state_file.write_text(json.dumps({"expires_at": time.time()+expires_in}))

    def test_start(self):
        """Connect with the safe flags, for 2 hours."""
        self.help.start()
        self.assertEqual(self.calls, [("up", *remote_help.UP_FLAGS)])
        self.assertAlmostEqual(self.help.expires_at(), time.time()+7200, delta=5)

    def test_setup_key_by_file(self):
        """The key is given by a file, deleted after use."""
        self.status = "NeedsLogin"
        self.help.start(" SECRET-KEY ")
        self.assertEqual(self.key_read, "SECRET-KEY")
        self.assertNotIn("SECRET-KEY", self.calls[0])
        self.assertFalse(Path(self.calls[0][-1]).exists())

    def test_setup_key_required(self):
        """Without registration nor key, nothing is done."""
        self.status = "NeedsLogin"
        with self.assertRaises(RemoteHelpException):
            self.help.start()
        self.assertEqual(self.calls, [])

    def test_code_field_always_available(self):
        """NetBird says 'Idle' after a failed enrollment: the code must still be asked."""
        conf = self.help.state_file.parent / "openhems.yaml"
        conf.write_text("server:\n  port: 8000\n")
        data = {"paths": ["unused-default", str(conf)]}
        page = Path(__file__).parents[1] / "src/openhems/modules/web/pages/03_Support.py"
        web = "openhems.modules.web.web_streamlit."
        for status in ("NeedsLogin", "Idle"):
            self.status = status
            with patch(web+"get_http_configuration", lambda: data), \
                    patch(web+"OpenhemsHTTPServer.get_socket_client"):
                app = AppTest.from_file(str(page), default_timeout=30).run()
            self.assertEqual([t.label for t in app.text_input], ["Code d'assistance"], status)

    def test_env_required(self):
        """Without OPENHEMS_VPN=1, nothing can be started."""
        with patch.dict(os.environ, {"OPENHEMS_VPN": "0"}):
            with self.assertRaises(RemoteHelpException):
                self.help.start()
            self.assertIsNone(remote_help.from_session_data({}))
        self.assertEqual(self.calls, [])

    def test_already_connected(self):
        """A connection not made by OpenHEMS is not touched."""
        self.status = "Connected"
        with self.assertRaises(RemoteHelpException):
            self.help.start()
        self.help.check()
        self.assertEqual(self.calls, [])

    def test_failed_start(self):
        """If connection fails, disconnect and forget the session."""
        self.fail = {"up"}
        with self.assertRaises(RemoteHelpException):
            self.help.start()
        self.assertEqual(self.calls[-1], ("down",))
        self.assertIsNone(self.help.expires_at())

    def test_running(self):
        """Before the deadline, the watchdog does nothing."""
        self.session(600)
        self.help.check()
        self.assertEqual(self.calls, [])

    def test_expired(self):
        """After the deadline, the watchdog disconnects."""
        self.session(-1)
        self.help.check()
        self.assertEqual(self.calls, [("down",)])
        self.assertIsNone(self.help.expires_at())

    def test_retry(self):
        """If disconnection fails, it is tried again."""
        self.session(-1)
        self.fail = {"down"}
        self.help.check()
        self.assertIsNotNone(self.help.expires_at())
        self.fail = set()
        self.help.check()
        self.assertIsNone(self.help.expires_at())

    def test_corrupted_file(self):
        """An unreadable session is over."""
        self.help.state_file.write_text("{")
        self.help.check()
        self.assertEqual(self.calls, [("down",)])

    def test_deadline_too_far(self):
        """A session can't last more than 2 hours."""
        self.session(86400)
        self.help.check()
        self.assertEqual(self.calls, [("down",)])

    def test_feature_disabled_during_session(self):
        """Removing OPENHEMS_VPN=1 ends the session."""
        self.session(600)
        with patch.dict(os.environ, {"OPENHEMS_VPN": "0"}):
            self.help.check()
        self.assertEqual(self.calls, [("down",)])


if __name__ == '__main__':
    unittest.main()
