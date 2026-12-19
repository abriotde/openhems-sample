#!/bin/env python
"""
Conso API (Linky load curve, for users without instantaneous power):
 client, forecast of the planner, and settings of the configuration assistant.
"""
import copy
import logging
import shutil
import tempfile
import unittest
from datetime import datetime, date, time
from pathlib import Path
from unittest.mock import patch, MagicMock
import requests
import yaml
from tests import utils
from openhems.modules.planner import FranceLinkyApi, FranceLinkyApiError, HistoryProfile, get_driver
from openhems.modules.web.assistant import model
from openhems.modules.web.config_secrets import MASK, mask_config, mask_text, unmask

PRM = "12345678901234"
TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJwcm0iOiIxMjM0NSJ9.c2lnbmF0dXJl"
TODAY = datetime(2026, 12, 19, 15, 0, 0) # After the time of the day when we request


def answer(day, powers, status=200, offset=""):
    """Response of Conso API : a point is dated at the END of its 30 minutes."""
    points = []
    for i, power in enumerate(powers):
        minutes = (i + 1) * 30
        points.append({"v": str(power),
            "d": f"{day} {minutes // 60 % 24:02d}:{minutes % 60:02d}:00{offset}"})
    response = MagicMock()
    response.status_code = status
    response.text = "{}"
    response.json.return_value = {
        "grandeur": [{"grandeurMetier": "CONS", "grandeurPhysique": "PA", "points": points},
            {"grandeurMetier": "PROD", "points": [{"v": "99999", "d": f"{day} 01:00:00"}]}]}
    return response


class TestConsoApi(unittest.TestCase):
    """Client of Conso API."""

    def setUp(self):  # pylint: disable=invalid-name
        self.api = FranceLinkyApi(TOKEN, PRM, days=2)

    def test_configured(self):
        """A token and a PRM of 14 digits are needed."""
        self.assertTrue(self.api.is_configured())
        self.assertFalse(FranceLinkyApi("", PRM).is_configured())
        self.assertFalse(FranceLinkyApi(TOKEN, "123").is_configured())
        self.assertFalse(FranceLinkyApi(TOKEN, None).is_configured())
        self.assertTrue(FranceLinkyApi(TOKEN, int(PRM)).is_configured())

    def test_start_time_stable_between_6_and_10(self):
        """Each PRM has its own time, which never changes."""
        times = {FranceLinkyApi(TOKEN, str(i).zfill(14)).get_start_time() for i in range(50)}
        self.assertGreater(len(times), 10)
        for moment in times:
            self.assertTrue(time(6) <= moment < time(10))
        self.assertEqual(self.api.get_start_time(), FranceLinkyApi(TOKEN, PRM).get_start_time())

    def test_parse(self):
        """Production is ignored, the date is the end of the interval."""
        points = FranceLinkyApi.parse(answer("2026-12-18", [100, 200]).json())
        self.assertEqual(points, [(datetime(2026, 12, 18, 0, 0), 100.0),
            (datetime(2026, 12, 18, 0, 30), 200.0)])

    def test_parse_invalid_points_and_format(self):
        """Holes are skipped, an unknown format is an error."""
        data = {"grandeur": [{"points": [{"v": "x", "d": "2026-12-18 01:00:00"},
            {"d": "2026-12-18 01:30:00"}, {"v": "5", "d": "2026-12-18T02:00:00"}]}]}
        self.assertEqual(FranceLinkyApi.parse(data), [(datetime(2026, 12, 18, 1, 30), 5.0)])
        with self.assertRaises(ValueError):
            FranceLinkyApi.parse({"status": 200})

    def test_request(self):
        """Token in the header, new parameters, one request for all missing days."""
        with patch("requests.get", return_value=answer("2026-12-18", [100, 200])) as get:
            self.assertTrue(self.api.refresh(TODAY))
        args, kwargs = get.call_args
        self.assertTrue(args[0].endswith("/api/courbe_de_charge_consommation"))
        self.assertEqual(kwargs["params"], {"pointId": PRM,
            "dateDebut": "2026-12-17", "dateFin": "2026-12-19"})
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer "+TOKEN)
        self.assertIn("OpenHEMS", kwargs["headers"]["User-Agent"])
        self.assertEqual(self.api.get_missing_days(TODAY.date()), [date(2026, 12, 17)])

    def test_not_before_the_time_of_the_day(self):
        """No request in the night."""
        with patch("requests.get") as get:
            self.assertFalse(self.api.refresh(datetime(2026, 12, 19, 5, 0)))
        get.assert_not_called()

    def test_day_with_data_never_requested_again(self):
        """Without missing day, nothing is called."""
        with patch("requests.get") as get:
            get.side_effect = [answer("2026-12-18", [1]), answer("2026-12-17", [1])]
            self.api.refresh(TODAY)
            self.api.refresh(datetime(2026, 12, 19, 22, 0))
            self.api.refresh(datetime(2026, 12, 20, 0, 10)) # Next day : 2026-12-19 is missing
        self.assertEqual(get.call_count, 2)

    def test_retry_delay(self):
        """Without data, try again only after some hours."""
        with patch("requests.get", return_value=answer("2026-12-18", [])) as get:
            self.assertFalse(self.api.refresh(TODAY))
            self.assertFalse(self.api.refresh(datetime(2026, 12, 19, 16, 0)))
            self.assertEqual(get.call_count, 1)
            self.api.refresh(datetime(2026, 12, 19, 21, 30))
            self.assertEqual(get.call_count, 2)

    def test_errors_never_raise_and_wait_a_day(self):
        """A refused token is not retried before 24 hours."""
        bad = answer("2026-12-18", [], status=401)
        with patch("requests.get", return_value=bad) as get, \
                self.assertLogs(level="ERROR") as logs:
            self.api.logger = logging.getLogger()
            self.assertFalse(self.api.refresh(TODAY))
            self.assertFalse(self.api.refresh(datetime(2026, 12, 19, 23, 0)))
            self.assertEqual(get.call_count, 1)
            self.api.refresh(datetime(2026, 12, 20, 16, 0))
            self.assertEqual(get.call_count, 2)
        self.assertIn("conso.boris.sh", logs.output[0])
        self.assertNotIn(TOKEN, "".join(logs.output))

    def test_network_error(self):
        """No Internet : no exception."""
        with patch("requests.get", side_effect=requests.ConnectionError("down")):
            self.assertFalse(self.api.refresh(TODAY))

    def test_error_object(self):
        """The status and a short body are kept."""
        error = FranceLinkyApiError(404, "x"*1000)
        self.assertEqual(error.status, 404)
        self.assertEqual(len(error.body), 500)

    def test_mean_by_slot(self):
        """Mean of the same time of several days, in 30 or 60 minutes slots."""
        with patch("requests.get") as get:
            get.return_value = answer("2026-12-18", [100, 300])
            self.api.refresh(TODAY)
        self.assertEqual(self.api.mean_by_slot(30), {0: 100.0, 1: 300.0})
        self.assertEqual(self.api.mean_by_slot(60), {0: 200.0})
        self.assertEqual(self.api.mean_by_slot(15), {0: 100.0, 1: 100.0, 2: 300.0, 3: 300.0})

    def test_a_day_requested_twice_is_not_counted_twice(self):
        """When only one day is missing, the others of the request are replaced."""
        with patch("requests.get", return_value=answer("2026-12-18", [100, 300])):
            self.api.refresh(TODAY)
            self.api.get_missing_days = lambda today: [date(2026, 12, 18)]
            self.api.refresh(datetime(2026, 12, 20, 15, 0))
        self.assertEqual(self.api.mean_by_slot(30), {0: 100.0, 1: 300.0})

    def test_timezone_is_converted(self):
        """A date with a time zone is converted to local time without time zone."""
        data = {"grandeur": [{"points": [{"v": "1", "d": "2026-12-18T10:30:00+00:00"}]}]}
        start = FranceLinkyApi.parse(data)[0][0]
        self.assertIsNone(start.tzinfo)


class TestForecast(unittest.TestCase):
    """Conso API only completes the history recorded by OpenHEMS."""

    def test_external_base_without_history(self):
        """No history : the Linky consumption is used."""
        profile = HistoryProfile(30, {1: 250.0}).fit(None, TODAY)
        self.assertEqual(profile.base(datetime(2026, 12, 20, 0, 40)), 250.0)
        self.assertIsNone(profile.base(datetime(2026, 12, 20, 3, 0)))

    def test_history_has_priority(self):
        """Recorded values are better than the Linky ones."""
        profile = HistoryProfile(30, {1: 250.0})
        profile._base[1] = 80.0 # pylint: disable=protected-access
        self.assertEqual(profile.base(datetime(2026, 12, 20, 0, 40)), 80.0)


GRID_CONFIG = {
    "api": {"url": "http://localhost:8123/api", "long_lived_token": "x"},
    "network": {"nodes": [{"id": "linky", "class": "publicpowergrid", "maxPower": 6000,
        "contract": {"class": "generic", "defaultPrice": 0.2}}]},
}


class TestAssistant(unittest.TestCase):
    """Settings of Conso API in the assistant, only without instantaneous power."""

    def setUp(self):  # pylint: disable=invalid-name
        self.config = copy.deepcopy(GRID_CONFIG)
        self.config["network"]["nodes"][0]["currentPower"] = "sensor.grid"
        self.draft = model.load_draft(self.config)

    def test_with_tic_nothing_to_set(self):
        """With a sensor, the configuration is untouched."""
        self.assertTrue(self.draft.grid.has_tic)
        self.assertEqual(model.build_config(self.draft, self.config), self.config)

    def test_without_tic_needs_prm_and_token(self):
        """The sensor is not required, but the PRM and the token are."""
        self.draft.grid.has_tic = False
        self.draft.grid.power_id = ""
        errors = model.check_grid(self.draft)
        self.assertEqual(len(errors), 2)
        self.draft.grid.conso_prm = "123"
        self.draft.grid.conso_token = TOKEN
        self.assertEqual(len(model.check_grid(self.draft)), 1)
        self.draft.grid.conso_prm = PRM
        self.assertEqual(model.check_grid(self.draft), [])
        self.assertTrue(any("Conso API" in w for w in model.get_warnings(self.draft, self.config)))

    def test_without_tic_writes_api_and_removes_sensor(self):
        """The settings go to 'api', the grid has no sensor."""
        self.draft.grid.has_tic = False
        self.draft.grid.power_id = ""
        self.draft.grid.conso_prm = PRM
        self.draft.grid.conso_token = TOKEN
        new = model.build_config(self.draft, self.config)
        self.assertNotIn("currentPower", new["network"]["nodes"][0])
        self.assertEqual(new["driver"], {"class": "france_linky", "version": 2.0,
            "conso_prm": PRM, "conso_token": TOKEN})
        self.assertNotIn("conso_token", new["api"])
        self.assertEqual(new["api"]["long_lived_token"], "x")
        again = model.load_draft(new)
        self.assertFalse(again.grid.has_tic)
        self.assertTrue(again.grid.conso_token_saved)
        self.assertEqual(again.grid.conso_prm, PRM)
        self.assertEqual(model.build_config(again, new), new) # Nothing to change

    def test_saved_token_is_kept(self):
        """An empty token field keeps the saved token."""
        config = copy.deepcopy(self.config)
        del config["network"]["nodes"][0]["currentPower"]
        config["driver"] = {"class": "france_linky", "version": 2.0,
            "conso_token": TOKEN, "conso_prm": PRM}
        draft = model.load_draft(config)
        self.assertFalse(draft.grid.has_tic)
        self.assertEqual(draft.grid.conso_token, "")
        self.assertEqual(model.check_grid(draft), [])
        self.assertEqual(model.build_config(draft, config), config)
        draft.grid.conso_prm = "98765432109876"
        new = model.build_config(draft, config)
        self.assertEqual(new["driver"]["conso_token"], TOKEN)
        self.assertEqual(new["driver"]["conso_prm"], "98765432109876")


class TestCoreWithoutTic(utils.TestStrategy):
    """The core starts without sensor for the grid, only if Conso API is configured."""

    def _config(self, conso:bool):
        """Fake network where the grid has no currentPower."""
        source = utils.ROOT_PATH / "tests/data/openhems_fake4tests.yaml"
        config = yaml.safe_load(source.read_text(encoding="utf-8"))
        del config["network"]["nodes"][0]["currentPower"]
        config["server"]["strategies"] = [{"class": "planner", "id": "planner", "freq": 15}]
        for node in config["network"]["nodes"][1:]:
            node["strategy"] = "planner"
        if conso:
            config["driver"] = {"class": "france_linky", "version": 2.0,
                "conso_token": TOKEN, "conso_prm": PRM}
        path = Path(tempfile.mkdtemp()) / "openhems.yaml"
        self.addCleanup(shutil.rmtree, path.parent)
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        return path

    def test_starts_with_conso_api(self):
        """The grid has no power, the planner knows Conso API."""
        with patch("requests.get", return_value=answer("2026-12-18", [500]*48)):
            self.init(self._config(True), now=datetime(2026, 12, 19, 15, 0))
            grid = self.get_network().get_publicpowergrid()
            self.assertEqual(grid.get_current_power(), 0)
            strategy = self.app.server.strategies[0]
            self.assertTrue(strategy.driver.is_configured())

    def test_refused_without_conso_api(self):
        """Without Conso API, a grid without sensor is still a configuration error."""
        self.init(self._config(False))
        self.assertIsNone(self.get_network().get_publicpowergrid())


class TestDriverFactory(unittest.TestCase):
    """The 'driver' section of the configuration."""

    class Conf:
        """Minimal configuration."""
        def __init__(self, **values):
            self.values = values

        def get(self, key):
            """Value of a key"""
            return self.values.get(key)

    def test_driver(self):
        """The class and the version are checked."""
        good = {"driver.class": "france_linky", "driver.version": 2.0,
            "driver.conso_token": TOKEN, "driver.conso_prm": PRM}
        self.assertIsInstance(get_driver(self.Conf(**good)), FranceLinkyApi)
        self.assertIsNone(get_driver(self.Conf()))
        with self.assertLogs(level="ERROR"):
            self.assertIsNone(get_driver(self.Conf(**good | {"driver.class": "spain"})))
        with self.assertLogs(level="ERROR"):
            self.assertIsNone(get_driver(self.Conf(**good | {"driver.version": 1.0})))
        self.assertIsNone(get_driver(self.Conf(**good | {"driver.conso_prm": "1"})))
        self.assertTrue(FranceLinkyApi.is_supported_version("2"))


class TestSecrets(unittest.TestCase):
    """The Conso API token is hidden like the other ones."""

    def test_masked(self):
        """The web interface never gets the token."""
        config = {"driver": {"class": "france_linky", "conso_token": TOKEN, "conso_prm": PRM}}
        self.assertEqual(mask_config(config)["driver"]["conso_token"], MASK)
        text = f"driver:\n  conso_token: {TOKEN}\n  conso_prm: '{PRM}'\n"
        self.assertEqual(mask_text(text),
            f"driver:\n  conso_token: {MASK}\n  conso_prm: '{PRM}'\n")

    def test_restored_and_server_change_does_not_ask_it(self):
        """A masked token is restored; changing the server needs only its own secrets."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "openhems.yaml"
            path.write_text(f"api:\n  url: http://a/api\ndriver:\n  conso_token: {TOKEN}\n")
            sent = f"api:\n  url: http://b/api\ndriver:\n  conso_token: {MASK}\n"
            saved = unmask(sent, [path], path)
        self.assertIn(TOKEN, saved)
        self.assertIn("http://b/api", saved)


if __name__ == '__main__':
    unittest.main()
