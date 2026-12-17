#!/usr/bin/env python3
"""
Core <-> web Unix-socket protocol (L4 OHEMS-IPC-D-001).
Scenarios: tags @T-IPC-* in functional.feature.
"""
import json
import shutil
import socket
import tempfile
import time
import unittest
from pathlib import Path
from openhems.unix_socket_server import UnixSocketServer
from openhems.modules.network.schedule import DurationSchedule


class TestIpc(unittest.TestCase):
    """UnixSocketServer with a dict of schedules."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.path = str(Path(tmp) / "t.sock")
        self.schedule = {"a": DurationSchedule("a", "A")}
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
        client.send(json.dumps(payload).encode("utf-8") + b"\n")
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
                                        "timeout_dt": None, "mode": "duration",
                                        "modes": ["duration"], "energy": 0.0,
                                        "idle_delay": 0, "idle_power": 5}})

    # T-IPC-2 verifies IPC-D update_schedule
    def test_update_schedule(self):
        """update_schedule sets duration and timeout (16 first characters of the date used)."""
        answer = self.request({"action": "update_schedule", "id": "a", "duration": 600,
                               "timeout": "2030-01-02T03:04:59"})
        self.assertEqual(json.loads(answer), {"status": "ok"})
        self.assertEqual(self.schedule["a"].current().duration, 600)
        self.assertEqual(self.schedule["a"].current().timeout.strftime("%Y-%m-%d %H:%M"),
                         "2030-01-02 03:04")

    # T-IPC-3 verifies IPC-D unknown action
    def test_unknown_action_closes_without_answer(self):
        """An unknown action gets no reply (connection closed)."""
        self.assertEqual(self.request({"action": "nope"}), b"")

    # T-IPC-4 verifies WEB-F-009 / SAF-F-006 robustness — F-014
    def test_unknown_id_does_not_kill_server(self):
        """A bad id must not stop the server (F-014)."""
        self.request({"action": "update_schedule", "id": "zzz"})
        answer = self.request({"action": "get_schedule"})
        self.assertIsNotNone(answer)

    def test_long_request_in_many_parts(self):
        """A request bigger than one recv(), received in many parts, is read entirely."""
        payload = json.dumps({"action": "update_schedule", "id": "a", "duration": 600,
                              "padding": "x"*20000}).encode("utf-8") + b"\n"
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2)
            client.connect(self.path)
            client.sendall(payload[:100])
            time.sleep(0.2)
            client.sendall(payload[100:])
            self.assertEqual(json.loads(client.recv(8192)), {"status": "ok"})

    def test_silent_client_does_not_block_others(self):
        """A client which connects and says nothing must not block the server."""
        with socket.socket(socket.AF_UNIX) as silent:
            silent.connect(self.path)
            time.sleep(0.2)
            self.assertIsNotNone(self.request({"action": "get_schedule"}, timeout=1))

    def test_incomplete_request_is_dropped(self):
        """A client which never ends its request is disconnected after the timeout."""
        self.server.REQUEST_TIMEOUT = 0.3
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2)
            client.connect(self.path)
            client.sendall(b'{"action":')
            self.assertEqual(client.recv(8192), b"")


if __name__ == '__main__':
    unittest.main()
