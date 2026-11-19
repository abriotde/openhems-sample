#!/usr/bin/env python3
"""
Core <-> web Unix-socket protocol (L4 OHEMS-IPC-D-001). Scenarios: tags @T-IPC-* in functional.feature.
"""
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
# pylint: disable=wrong-import-position, import-error
sys.path.append(str(Path(__file__).parents[1] / "src"))
from openhems.unix_socket_server import UnixSocketServer
from openhems.modules.network.schedule import OpenHEMSSchedule


class TestIpc(unittest.TestCase):
    """UnixSocketServer with a dict of schedules."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "t.sock")
        self.schedule = {"a": OpenHEMSSchedule("a", "A")}
        self.server = UnixSocketServer(self.schedule, None, socket_path=self.path)
        self.server.start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.server.close()

    def request(self, payload, timeout=2):
        """Send one JSON request, return the raw answer (b'' when closed, None on timeout)."""
        client = socket.socket(socket.AF_UNIX)
        client.settimeout(timeout)
        client.connect(self.path)
        client.send(json.dumps(payload).encode("utf-8"))
        try:
            return client.recv(8192)
        except socket.timeout:
            return None
        finally:
            client.close()

    # T-IPC-1 verifies IPC-D get_schedule
    def test_get_schedule(self):
        """get_schedule returns the JSON export of each schedule."""
        answer = json.loads(self.request({"action": "get_schedule"}))
        self.assertEqual(answer, {"a": {"name": "A", "duration": 0, "timeout": "0",
                                        "timeout_dt": None}})

    # T-IPC-2 verifies IPC-D update_schedule
    def test_update_schedule(self):
        """update_schedule sets duration and timeout (16 first characters of the date used)."""
        answer = self.request({"action": "update_schedule", "id": "a", "duration": 600,
                               "timeout": "2030-01-02T03:04:59"})
        self.assertEqual(json.loads(answer), {"status": "ok"})
        self.assertEqual(self.schedule["a"].duration, 600)
        self.assertEqual(self.schedule["a"].timeout.strftime("%Y-%m-%d %H:%M"), "2030-01-02 03:04")

    # T-IPC-3 verifies IPC-D unknown action
    def test_unknown_action_closes_without_answer(self):
        """An unknown action gets no reply (connection closed)."""
        self.assertEqual(self.request({"action": "nope"}), b"")

    # T-IPC-4 verifies WEB-F-009 / SAF-F-006 robustness — F-014
    @unittest.expectedFailure
    def test_unknown_id_does_not_kill_server(self):
        """A bad id must not stop the server (currently the accept thread dies: F-014)."""
        self.request({"action": "update_schedule", "id": "zzz"})
        answer = self.request({"action": "get_schedule"})
        self.assertIsNotNone(answer)


if __name__ == '__main__':
    unittest.main()
