"""
A fake Home-Assistant REST server for tests (no hardware, no real Home-Assistant).

It implements the calls OpenHEMS uses (contract: L4-detailed/ha-integration.md, OHEMS-HA-D-001):
  GET  /api/states            GET /api/states/<entity_id>      GET /api/components
  POST /api/services/switch/turn_on | turn_off   {"entity_id": ...}
  POST /api/services/notify/<service>            {"message": ..., ...}
It is stateful (switches change state, power sensors follow), records every request,
and can inject faults (HTTP errors, "unavailable" values, delays).

Usage:
    ha = FakeHA()
    ha.add_switch("car", watts=1800)
    ha.start()
    ...  # point `api.url` to ha.url (see ha_config())
    ha.stop()
"""
import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


@dataclass
class RecordedRequest:
    """One request received by the fake server."""
    method: str
    path: str
    body: dict | None = None


@dataclass
class _Fault:
    path: str
    status: int
    count: int
    delay: float = 0.0


@dataclass
class FakeHA:  # pylint: disable=too-many-instance-attributes
    """Fake Home-Assistant: states, switches with power sensors, a grid sensor, faults."""
    token: str = "test-token"
    base_load: float = 300.0          # W always consumed by the house
    solar: float = 0.0                # W produced (sensor.solar_power)
    states: dict = field(default_factory=dict)
    requests: list = field(default_factory=list)
    components: list = field(default_factory=lambda: ["switch", "sensor", "notify"])
    _devices: dict = field(default_factory=dict)   # switch entity -> (power sensor, watts)
    _faults: list = field(default_factory=list)
    _forced: set = field(default_factory=set)      # entities whose state is not derived
    _server: ThreadingHTTPServer = None
    _thread: threading.Thread = None
    _lock: threading.RLock = field(default_factory=threading.RLock)

    # ---- model -------------------------------------------------------------------------
    def set_state(self, entity_id, state, attributes=None):
        """Create or change an entity (state is stored as a string, like Home-Assistant)."""
        with self._lock:
            self.states[entity_id] = {
                "entity_id": entity_id, "state": str(state), "attributes": attributes or {}}

    def add_switch(self, name, watts, state="off"):
        """Create switch.<name> and sensor.<name>_power (watts when on, 0 when off)."""
        switch, sensor = f"switch.{name}", f"sensor.{name}_power"
        with self._lock:
            self._devices[switch] = (sensor, watts)
            self.set_state(switch, state)
            self.set_state(sensor, watts if state == "on" else 0)
        return switch, sensor

    def unavailable(self, entity_id):
        """Make an entity report 'unavailable' (Zigbee device offline...)."""
        self.set_state(entity_id, "unavailable")
        self._forced.add(entity_id)    # derived sensors no longer overwrite it

    def restore(self, entity_id):
        """Undo unavailable(): the entity is derived again."""
        self._forced.discard(entity_id)

    def fail_next(self, path_part, status=500, count=1, delay=0.0):
        """The next `count` requests whose path contains `path_part` answer `status`."""
        with self._lock:
            self._faults.append(_Fault(path_part, status, count, delay))

    def load_states(self, json_file):
        """Load a recorded `GET /api/states` dump (scrub secrets first!)."""
        for entity in json.loads(Path(json_file).read_text(encoding="utf-8")):
            self.set_state(entity["entity_id"], entity["state"], entity.get("attributes"))

    def _refresh(self):
        """Recompute derived sensors: grid = base + devices on - solar."""
        total = self.base_load - self.solar
        for switch, (sensor, watts) in self._devices.items():
            on = self.states[switch]["state"] == "on"
            if sensor not in self._forced:
                self.states[sensor]["state"] = str(watts if on else 0)
            total += watts if on else 0
        if "sensor.grid_power" not in self._forced:
            self.set_state("sensor.grid_power", round(total))
        if "sensor.solar_power" not in self._forced:
            self.set_state("sensor.solar_power", round(self.solar))

    # ---- assertions helpers ------------------------------------------------------------
    def calls(self, service):
        """Bodies of POST /api/services/<service>, e.g. calls('switch/turn_on')."""
        return [r.body for r in self.requests
                if r.method == "POST" and r.path == "/api/services/" + service]

    def state(self, entity_id):
        """Current state string of an entity."""
        return self.states[entity_id]["state"]

    # ---- server ------------------------------------------------------------------------
    @property
    def url(self):
        """Base URL to use as `api.url`."""
        return f"http://127.0.0.1:{self._server.server_address[1]}/api"

    def start(self):
        """Start on a free local port."""
        self._refresh()
        handler = _make_handler(self)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        """Stop the server."""
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._thread.join(5)

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.stop()

    def handle(self, method, path, body, auth):
        """Core logic: return (status, json-able). Called by the HTTP handler."""
        with self._lock:
            self.requests.append(RecordedRequest(method, path, body))
            for fault in list(self._faults):
                if fault.path in path:
                    fault.count -= 1
                    if fault.count <= 0:
                        self._faults.remove(fault)
                    if fault.delay:
                        time.sleep(fault.delay)
                    return fault.status, {"message": "injected fault"}
            if auth != "Bearer " + self.token:
                return 401, {"message": "401: Unauthorized"}
            self._refresh()
            return self._route(method, path, body)

    def _route(self, method, path, body):
        """Answer an authorized request (the caller holds the lock)."""
        if method == "GET" and path == "/api/states":
            return 200, list(self.states.values())
        if method == "GET" and path.startswith("/api/states/"):
            entity = self.states.get(path[len("/api/states/"):])
            return (200, entity) if entity else (404, {"message": "Entity not found."})
        if method == "GET" and path == "/api/components":
            return 200, self.components
        if method == "POST" and path.startswith("/api/services/switch/turn_"):
            return 200, self._turn(path.rsplit("_", 1)[1], (body or {}).get("entity_id"))
        if method == "POST" and path.startswith("/api/services/notify/"):
            return 200, []
        return 404, {"message": "404: Not Found"}

    def _turn(self, new_state, entity_id):
        """HA returns the list of changed states; [] when nothing changed."""
        entity = self.states.get(entity_id)
        if entity is None or entity["state"] == new_state:
            return []
        entity["state"] = new_state
        self._refresh()
        return [dict(entity)]


def _make_handler(fake):
    class Handler(BaseHTTPRequestHandler):
        """HTTP glue."""
        def _serve(self, method):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            status, payload = fake.handle(
                method, self.path, body, self.headers.get("Authorization"))
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # pylint: disable=invalid-name
            """GET"""
            self._serve("GET")

        def do_POST(self):  # pylint: disable=invalid-name
            """POST"""
            self._serve("POST")

        def log_message(self, *args):
            """Silence."""
    return Handler


def ha_config(path, ha, *, strategies=None, nodes=None, offpeak="22h-6h"):
    """
    Write an OpenHEMS YAML configuration using the fake HA and return its path.
    Default: grid + one switch `car` (switch.car / sensor.car_power) with the offpeak strategy,
    generic contract (no Internet needed).
    """
    import yaml  # pylint: disable=import-outside-toplevel
    conf = {
        "api": {"url": ha.url, "long_lived_token": ha.token},
        "server": {
            "loglevel": "error", "network": "homeassistant",
            "socketpath": str(Path(path).with_suffix(".sock")),
            "strategies": strategies or [{"class": "offpeak", "id": "offpeak"}],
        },
        "network": {"nodes": nodes or [
            {"id": "linky", "class": "PublicPowerGrid", "currentPower": "sensor.grid_power",
             "maxPower": 6000, "minPower": 0, "marginPower": 1000,
             "contract": {"class": "generic", "hoursRanges": [offpeak],
                          "defaultPrice": 0.1, "outRangePrice": 0.2}},
            {"id": "car", "class": "switch", "currentPower": "sensor.car_power",
             "maxPower": 2000, "isOn": "switch.car", "strategy": "offpeak", "priority": 50},
        ]},
    }
    Path(path).write_text(yaml.safe_dump(conf), encoding="utf-8")
    return Path(path)
