#!/usr/bin/env python3
"""
Check common functionnality
 of openhems.modules.energy_strategy.offpeak_strategy.OffPeakStrategy
"""

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
import logging
from unittest import mock
import yaml
import requests
# pylint: disable=wrong-import-position
# pylint: disable=import-error
ROOT_PATH = Path(__file__).parents[1]
sys.path.append(str(ROOT_PATH / "src"))
from openhems.modules.contract import (
    RTETempoContract
)
from openhems.modules.contract.generic_contract import GenericContract
from openhems.modules.contract.rte_contract import RTEHeuresCreusesContract
from openhems.modules.contract.sobry_contract import SobryContract, EpexSpotApi
from openhems.modules.contract.flexible_contract import FlexibleContract
from openhems.modules.contract.frank_contract import FrankContract
from openhems.modules.contract.contract import Contract
from openhems.modules.util import ConfigurationManager

logger = logging.getLogger(__name__)


class FakeEpexApi:
    """
    Fake EpexSpotApi: 15 minutes slots, the cheapest at 12h and more expensive far from it.
    Spot price of slot i (0..95) is 0.05 + abs(i-48)*0.001 EUR/kWh.
    So the 32 cheapest slots (8h) are 08h00 -> 16h00.
    """
    def __init__(self, available=True):
        self.available = available
        self.calls = 0

    def get_day(self, day, now=None):  # pylint: disable=invalid-name
        """ Same interface as EpexSpotApi.getDay() """
        del now
        self.calls += 1
        if not self.available:
            return []
        start = datetime(day.year, day.month, day.day)
        return [(start + timedelta(minutes=15*i), 0.05 + abs(i-48)*0.001) for i in range(96)]

    def get_price(self, attime, now=None):  # pylint: disable=invalid-name
        """ Same interface as EpexSpotApi.getPrice() """
        slots = self.get_day(attime.date(), now)
        found = [price for start, price in slots if start <= attime]
        return found[-1] if found else None


class TestSobryContract(unittest.TestCase):
    """
    Check SobryContract (SoFlex, indexed on EPEX Spot) without network access.
    """
    DAY = datetime(2025, 4, 10)

    def get_contract(self, **kwargs):
        """ Return a SobryContract using the fake API """
        return SobryContract(api=kwargs.pop("api", FakeEpexApi()), **kwargs)

    def at(self, hour, minute=0):
        """ Return datetime of the test day """
        return self.DAY.replace(hour=hour, minute=minute)

    def test_price(self):
        """ price = spot * coefficient + supplement, defaultPrice without forecast """
        contract = self.get_contract(coefficient=2.0, supplement=0.1, default_price=0.5)
        now = self.at(0)
        self.assertAlmostEqual(contract.get_price(now, self.at(12)), 0.05*2+0.1)
        self.assertAlmostEqual(contract.get_price(now, self.at(12, 14)), 0.05*2+0.1)
        self.assertAlmostEqual(contract.get_price(now, self.at(12, 15)), 0.051*2+0.1)
        self.assertAlmostEqual(contract.get_price(now, self.at(0)), 0.098*2+0.1)
        unknown = self.get_contract(api=FakeEpexApi(False), default_price=0.5)
        self.assertEqual(unknown.get_price(now, self.at(12)), 0.5)

    def test_known_until(self):
        """The end of known prices: the end of the last available day"""
        api = FakeEpexApi()
        contract = self.get_contract(api=api)
        now = self.at(10)
        self.assertEqual(contract.get_known_until(now), self.DAY + timedelta(days=3))
        # Tomorrow and after are not published yet
        class TodayOnly(FakeEpexApi):
            """ Only the day of the test """
            def get_day(self, day, now=None):
                return super().get_day(day, now) if day == TestSobryContract.DAY.date() else []
        contract = self.get_contract(api=TodayOnly())
        self.assertEqual(contract.get_known_until(now), self.DAY + timedelta(days=1))
        # Nothing: the begin of today
        contract = self.get_contract(api=FakeEpexApi(False))
        self.assertEqual(contract.get_known_until(now), self.DAY)
        # Fixed prices are always known
        self.assertIsNone(GenericContract().get_known_until(now))

    def test_forecast(self):
        """ getForecast() gives slots from the current one, over several days """
        contract = self.get_contract(supplement=1.0)
        forecast = contract.get_forecast(self.at(23, 50), hours=2)
        # Slot of 23h45 and the 8 slots of the next 2 hours
        self.assertEqual(forecast[0][0], self.at(23, 45))
        self.assertEqual(forecast[1][0], self.at(0).replace(day=11))
        self.assertEqual(len(forecast), 1+8)
        self.assertGreater(forecast[0][1], 1.0)

    def test_hours_ranges(self):
        """ One range by slot, covering the 24h """
        contract = self.get_contract()
        ranges = contract.get_hours_ranges(self.at(0)).ranges
        self.assertEqual(len(ranges), 96)
        self.assertEqual(str(ranges[0][0]), "00h00")
        self.assertEqual(str(ranges[1][0]), "00h15")
        self.assertEqual(str(ranges[-1][1]), "00h00")
        self.assertAlmostEqual(contract.get_peak_price(self.at(0)), 0.098)
        self.assertAlmostEqual(contract.get_off_peak_price(self.at(0)), 0.05)
        unknown = self.get_contract(api=FakeEpexApi(False), default_price=0.5)
        self.assertTrue(unknown.get_hours_ranges(self.at(0)).is_empty())
        self.assertFalse(unknown.in_offpeak_range(self.at(0), self.at(12)))
        self.assertEqual(unknown.get_offpeak_slots(self.at(0)), set())

    def test_offpeak_default_8h(self):
        """ By default, the 8 cheapest hours are off-peak, with a 15 minutes precision """
        contract = self.get_contract()
        self.assertEqual(len(contract.get_offpeak_slots(self.at(0))), 32)
        expected = {
            self.at(7, 59): False, self.at(8, 0): True, self.at(12, 0): True,
            self.at(15, 59): True, self.at(16, 0): False, self.at(0, 0): False
        }
        for attime, offpeak in expected.items():
            self.assertEqual(contract.in_offpeak_range(attime, attime), offpeak, str(attime))
        ranges = contract.get_off_peak_hours_ranges(self.at(0))
        self.assertEqual(len(ranges), 1, "Contiguous slots are merged")
        self.assertEqual((str(ranges[0][0]), str(ranges[0][1])), ("08h00", "16h00"))

    def test_offpeak_hours(self):
        """ offpeakHours is a duration which can be any multiple of the slot duration """
        for hours, nb_slots in ((2, 8), (0.25, 1), (5.5, 22), (0, 0)):
            contract = self.get_contract(offpeak_hours=hours)
            self.assertEqual(len(contract.get_offpeak_slots(self.at(0))), nb_slots, hours)
        contract = self.get_contract(offpeak_hours=2)
        ranges = contract.get_off_peak_hours_ranges(self.at(0))
        self.assertEqual((str(ranges[0][0]), str(ranges[0][1])), ("11h00", "13h00"))
        self.assertTrue(contract.in_offpeak_range(self.at(0), self.at(11, 0)))
        self.assertFalse(contract.in_offpeak_range(self.at(0), self.at(13, 0)))

    def test_max_offpeak_price(self):
        """ A slot with a price above maxOffpeakPrice is never off-peak """
        contract = self.get_contract(max_offpeak_price=0.0605)
        # Slots with price<=0.0605: |i-48|<=10 => 21 slots (less than 8h): 09h30 -> 14h45
        self.assertEqual(len(contract.get_offpeak_slots(self.at(0))), 21)
        self.assertFalse(contract.in_offpeak_range(self.at(0), self.at(9, 15)))
        self.assertTrue(contract.in_offpeak_range(self.at(0), self.at(9, 30)))
        self.assertTrue(contract.in_offpeak_range(self.at(0), self.at(14, 30)))
        self.assertFalse(contract.in_offpeak_range(self.at(0), self.at(14, 45)))
        # The limit includes supplement and coefficient
        contract = self.get_contract(supplement=0.1, coefficient=1, max_offpeak_price=0.06)
        self.assertEqual(len(contract.get_offpeak_slots(self.at(0))), 0)
        self.assertFalse(contract.in_offpeak_range(self.at(0), self.at(12)))
        # Limit not reached: no effect
        contract = self.get_contract(max_offpeak_price=1)
        self.assertEqual(len(contract.get_offpeak_slots(self.at(0))), 32)

    def test_offpeak_cache(self):
        """ A day is read once from the API """
        api = FakeEpexApi()
        contract = self.get_contract(api=api)
        for minute in range(0, 60, 15):
            contract.in_offpeak_range(self.at(0), self.at(9, minute))
            contract.get_price(self.at(0), self.at(9, minute))
        contract.get_hours_ranges(self.at(0))
        self.assertEqual(api.calls, 1)

    def test_from_dict(self):
        """ Contract is created from configuration, with default values """
        conf = ConfigurationManager()
        contract = Contract.get_contract({"class": "Sobry"}, conf, None)
        self.assertIsInstance(contract, SobryContract)
        self.assertEqual(contract.offpeak_hours, 8)
        self.assertIsNone(contract.max_offpeak_price)
        contract = Contract.get_contract(
            {"class": "SobryContract", "offpeakHours": 6, "maxOffpeakPrice": 0.25,
             "supplement": 0.2, "coefficient": 1.1}, conf, None)
        self.assertEqual(contract.offpeak_hours, 6)
        self.assertEqual(contract.max_offpeak_price, 0.25)
        self.assertEqual(contract.supplement, 0.2)
        self.assertEqual(contract.coefficient, 1.1)


class TestFrankContract(unittest.TestCase):
    """
    Check FrankContract (Frank Énergie "Contrat dynamique") without network access.
    """
    DAY = datetime(2025, 4, 10)

    def test_price(self):
        """ price = (spot + supplyFee + supplement) * (1 + vat) """
        contract = FrankContract(api=FakeEpexApi(), supply_fee=0.02, supplement=0.08, vat=0.25,
            default_price=0.9)
        now = self.DAY
        self.assertAlmostEqual(contract.get_price(now, now.replace(hour=12)), (0.05+0.1)*1.25)
        self.assertAlmostEqual(contract.get_price(now, now.replace(hour=0)), (0.098+0.1)*1.25)
        unknown = FrankContract(api=FakeEpexApi(False), default_price=0.9)
        self.assertEqual(unknown.get_price(now, now.replace(hour=12)), 0.9)

    def test_negative_price(self):
        """ No ceiling: a very negative spot price is a negative and off-peak price """
        class NegativeApi(FakeEpexApi):
            """ Spot price negative from 12h to 14h """
            def get_day(self, day, now=None):
                return [(start, -0.5 if 12 <= start.hour < 14 else 0.1)
                    for start, _ in super().get_day(day, now)]
        contract = FrankContract(api=NegativeApi(), offpeak_hours=2, max_offpeak_price=0.0)
        now = self.DAY
        self.assertLess(contract.get_price(now, now.replace(hour=13)), 0)
        self.assertTrue(contract.in_offpeak_range(now, now.replace(hour=13)))
        self.assertFalse(contract.in_offpeak_range(now, now.replace(hour=14)))
        self.assertEqual(len(contract.get_offpeak_slots(now)), 8)

    def test_from_dict(self):
        """ Contract is created from configuration, with default values """
        conf = ConfigurationManager()
        for classname in ("Frank", "FrankContract", "FrankEnergie"):
            contract = Contract.get_contract({"class": classname}, conf, None)
            self.assertIsInstance(contract, FrankContract)
            self.assertIsInstance(contract, FlexibleContract)
        self.assertEqual(contract.supply_fee, 0.019)
        self.assertEqual(contract.vat, 0.2)
        self.assertEqual(contract.offpeak_hours, 8)
        contract = Contract.get_contract(
            {"class": "Frank", "supplyFee": 0.03, "vat": 0.1, "supplement": 0.05,
             "offpeakHours": 4}, conf, None)
        self.assertEqual((contract.supply_fee, contract.vat, contract.supplement),
                         (0.03, 0.1, 0.05))
        self.assertEqual(contract.offpeak_hours, 4)
        self.assertIn("FrankContract(", str(contract))


class HourlyContract(FlexibleContract):  # pylint: disable=too-few-public-methods
    """
    Minimal FlexibleContract: only getSlots() is implemented, with 1 hour slots.
    Price of hour h is 0.30 for 0h-6h, 0.10 for 6h-12h, 0.20 for 12h-24h (cheapest in morning).
    """
    def get_slots(self, day, now=None):  # pylint: disable=invalid-name, unused-argument
        """ 24 hourly slots of the day """
        start = datetime(day.year, day.month, day.day)
        return [(start + timedelta(hours=h), 0.3 if h < 6 else 0.1 if h < 12 else 0.2)
                for h in range(24)]


class TestFlexibleContract(unittest.TestCase):
    """
    Check FlexibleContract with a contract which is not Sobry.
    """
    DAY = datetime(2025, 4, 10)

    def test_abstract(self):
        """ getSlots() must be implemented """
        with self.assertRaises(NotImplementedError):
            FlexibleContract().get_price(self.DAY)

    def test_hourly_slots(self):
        """ Off-peak is computed on slots of any duration """
        contract = HourlyContract(offpeak_hours=8)
        day = self.DAY
        self.assertEqual(contract.get_price(day, day.replace(hour=7, minute=30)), 0.1)
        # 6 hours at 0.10 then 2 of the 0.20 ones, the first by time: 12h-14h
        ranges = contract.get_off_peak_hours_ranges(day)
        self.assertEqual([(str(b), str(e)) for b, e, _ in ranges],
            [("06h00", "14h00")])
        self.assertAlmostEqual(ranges[0][2], (6*0.1+2*0.2)/8)
        self.assertTrue(contract.in_offpeak_range(day, day.replace(hour=13, minute=59)))
        self.assertFalse(contract.in_offpeak_range(day, day.replace(hour=14)))
        contract = HourlyContract(offpeak_hours=8, max_offpeak_price=0.15)
        self.assertEqual(len(contract.get_offpeak_slots(day)), 6)
        self.assertFalse(contract.in_offpeak_range(day, day.replace(hour=13)))

    def test_from_dict_parameters(self):
        """ extractFlexibleFromDict() reads parameters of the contract """
        params = FlexibleContract.extract_flexible_from_dict(
            {"offpeakHours": 5, "maxOffpeakPrice": 0.3, "defaultPrice": 0.4},
            ConfigurationManager(), "sobry")
        self.assertEqual(params["offpeak_hours"], 5)
        self.assertEqual(params["max_offpeak_price"], 0.3)
        self.assertEqual(params["default_price"], 0.4)
        contract = HourlyContract(**params)
        self.assertEqual(contract.offpeak_hours, 5)
        self.assertIn("HourlyContract(", str(contract))

    def test_sobry_is_flexible(self):
        """ SobryContract is a FlexibleContract and a GenericContract """
        contract = SobryContract(api=FakeEpexApi())
        self.assertIsInstance(contract, FlexibleContract)
        self.assertIsInstance(contract, GenericContract)


class TestEpexSpotApi(unittest.TestCase):
    """
    Check EpexSpotApi with a mocked HTTP layer.
    """
    DAY = datetime(2025, 4, 10)

    @staticmethod
    def response(status=200, body=None):
        """ Return a fake requests response """
        resp = mock.Mock()
        resp.status_code = status
        resp.json.return_value = body
        return resp

    def body(self, nb=96, prices=None):
        """ Body like Energy-Charts one """
        start = int(self.DAY.timestamp())
        if prices is None:
            prices = [100.0+i for i in range(nb)]
        return {
            "unix_seconds": [start+900*i for i in range(nb)],
            "price": prices, "unit": "EUR / MWh"
        }

    def test_parse_and_cache(self):
        """ Convert EUR/MWh to EUR/kWh, ignore null price, and read a day only once """
        prices = [100.0+i for i in range(96)]
        prices[1] = None
        api = EpexSpotApi("FR")
        with mock.patch("requests.get", return_value=self.response(200, self.body(prices=prices))) \
                as get:
            slots = api.get_day(self.DAY.date())
            self.assertEqual(len(slots), 95)
            self.assertEqual(slots[0], (self.DAY, 0.1))
            self.assertEqual(slots[1][0], self.DAY+timedelta(minutes=30))
            self.assertAlmostEqual(api.get_price(self.DAY+timedelta(minutes=44)), 0.102)
            self.assertAlmostEqual(api.get_price(self.DAY+timedelta(minutes=45)), 0.103)
            self.assertEqual(get.call_count, 1)
            self.assertEqual(get.call_args.kwargs["params"]["bzn"], "FR")
            self.assertEqual(get.call_args.kwargs["params"]["start"], "2025-04-10")
            self.assertEqual(get.call_args.kwargs["params"]["end"], "2025-04-11")

    def test_not_available_retry(self):
        """ A not published day (404) is retried only after RETRY_DELAY """
        api = EpexSpotApi("FR")
        now = self.DAY
        with mock.patch("requests.get", return_value=self.response(404)) as get:
            self.assertEqual(api.get_day(self.DAY.date(), now), [])
            self.assertEqual(api.get_day(self.DAY.date(), now+timedelta(minutes=5)), [])
            self.assertEqual(get.call_count, 1)
            self.assertEqual(api.get_day(self.DAY.date(), now+api.RETRY_DELAY), [])
            self.assertEqual(get.call_count, 2)
        with mock.patch("requests.get", return_value=self.response(200, self.body())):
            self.assertEqual(len(api.get_day(self.DAY.date(), now+2*api.RETRY_DELAY)), 96)
            self.assertIsNotNone(api.get_price(self.DAY, now+2*api.RETRY_DELAY))

    def test_network_error(self):
        """ A network error gives no data instead of an exception """
        api = EpexSpotApi("FR")
        with mock.patch("requests.get", side_effect=requests.ConnectionError("down")):
            self.assertEqual(api.get_day(self.DAY.date()), [])
            self.assertIsNone(api.get_price(self.DAY))


class TestContractModule(unittest.TestCase):
    """
    Check common functionnality of contract module (openhems.modules.util)
    """
    DATETIME_STR_FORMAT = "%Y-%m-%d %H:%M:%S"
    DATE_STR_FORMAT = "%Y-%m-%d"
    _colors = None

    def get_contract_rtetempo(self):
        """
        Return a standard RteTempoContract
        """
        contract = RTETempoContract(color=None, color_next=None,
                offpeakprices={"bleu":0.1, "blanc":0.2, "rouge":0.3},
                peakprices = {"bleu":0.4, "blanc":0.5, "rouge":0.6})
        return contract

    def get_date(self, color):
        """
        Return a date with the color
        """
        if self._colors is None:
            current_date = datetime.now()
            conf_path = Path(__file__).parent / 'data' / 'contract_rtetempo_data.yaml'
            conf_date = datetime.strptime("1970-01-01 01:00:00", self.DATETIME_STR_FORMAT)
            conf = {}
            timedelta_1year = timedelta(days=360)
            if conf_path.exists():
                with conf_path.open('r', encoding="utf-8") as f:
                    conf = yaml.safe_load(f)
                    conf_date = conf['date']
            # callApiRteTempo() is valid only on last year.
            maxdate = conf_date + timedelta_1year
            if current_date >= maxdate: # more than 30 days, we refresh data
                # Without valid saved conf,
                # we search for the last 3 colors before current date,
                # and save them in conf file with the date of the oldest color
                colors = {}
                conf_date = current_date - timedelta(days=1)
                min_date = current_date - timedelta_1year
                contract = self.get_contract_rtetempo()
                while conf_date >= min_date and len(colors)<3:
                    date_str = conf_date.strftime(self.DATE_STR_FORMAT)
                    c = contract.call_api_rte_tempo(date_str)
                    colors[c] = date_str
                    conf_date -= timedelta(days=1)
                conf = {'date': conf_date, 'colors': colors}
                with conf_path.open(mode='w', encoding="utf-8") as f:
                    yaml.dump(conf, f)
            self._colors = conf['colors']
        return self._colors[color]

    # pylint: disable=invalid-name
    def check_offpeak(self, contract, price_offpeak, price_peak):
        """
        Check the contract is offpeak 23h-7h (default price on those, else other price).
        """
        night = datetime(2025, 4, 10, 2, 0, 0)
        day = datetime(2025, 4, 10, 12, 0, 0)
        self.assertEqual(contract.get_hours_ranges().check_range(night)[0], True)
        self.assertEqual(contract.get_hours_ranges().check_range(day)[0], False)
        self.assertEqual(contract.get_price(attime=night), price_offpeak)
        self.assertEqual(contract.get_price(attime=day), price_peak)

    def test_offpeak_hours_configuration_keys(self):
        """
        Off-peak hours/prices set in configuration must be used,
        whatever the key case or the historical name.
        """
        conf = ConfigurationManager()
        prices = {"defaultPrice": 0.1, "outRangePrice": 0.2}
        for key in ("offpeakhoursranges", "offpeakHoursRanges", "hoursRanges"):
            contract = GenericContract.fromdict({key: ["23h-7h"]} | prices, conf)
            self.check_offpeak(contract, 0.1, 0.2)
            # The node configuration is completed with an empty default of the main key.
            completed = {"offpeakhoursranges": [], key: ["23h-7h"]} | prices
            self.check_offpeak(GenericContract.fromdict(completed, conf), 0.1, 0.2)
        for suffix in ("price", "Price"):
            dict_conf = {"offpeakhoursranges": ["23h-7h"],
                "peak"+suffix: 0.27, "offpeak"+suffix: 0.2}
            contract = RTEHeuresCreusesContract.fromdict(dict_conf, conf)
            self.check_offpeak(contract, 0.2, 0.27)

    def test_offpeak_hours_default_values(self):
        """
        Without node configuration, rteheurescreuses uses the default offpeak hours and prices.
        """
        contract = RTEHeuresCreusesContract.fromdict({}, ConfigurationManager())
        night = datetime(2025, 4, 10, 2, 0, 0)
        self.assertTrue(contract.get_hours_ranges().check_range(night)[0])
        self.assertEqual(contract.get_price(attime=night), 0.2068)

    def test_rtetempo_colors(self):
        """
        Test default values/overridden/singleton/unknown key
        """
        contract = self.get_contract_rtetempo()
        # print("test_configurationsManager()")
        date_bleu = self.get_date("bleu")
        date_blanc = self.get_date("blanc")
        date_rouge = self.get_date("rouge")
        datetime_rouge = datetime.strptime(date_rouge + " 01:01:01", self.DATETIME_STR_FORMAT)
        before_date_rouge = (datetime_rouge - timedelta(days=1)).strftime(self.DATE_STR_FORMAT)
        self.assertEqual(contract.call_api_rte_tempo(date_bleu), "bleu")
        self.assertEqual(contract.call_api_rte_tempo(date_blanc), "blanc")
        self.assertEqual(contract.call_api_rte_tempo(date_rouge), "rouge")
        mydate = datetime.strptime(date_rouge + " 05:59:54", self.DATETIME_STR_FORMAT)
        self.assertEqual(contract.get_color_date(mydate), before_date_rouge)
        # test caches
        c1 = contract.get_next_color()
        c2 = contract.get_next_color()
        self.assertEqual(c1, c2)
        c1 = contract.get_cur_color()
        c2 = contract.get_cur_color()
        self.assertEqual(c1, c2)

    def test_rtetempo_hoursranges(self): # pylint: disable=too-many-locals
        """
        Test RteContract.getHoursRanges() change .
        Test HoursRanges change when occure timeout/timeStart.
        """
        contract = self.get_contract_rtetempo()
        date_rouge = self.get_date("rouge")
        datetime_rouge = datetime.strptime(date_rouge + " 01:01:01", self.DATETIME_STR_FORMAT)
        before_date_rouge = (datetime_rouge - timedelta(days=1)).strftime(self.DATE_STR_FORMAT)
        after_date_rouge = (datetime_rouge + timedelta(days=1)).strftime(self.DATE_STR_FORMAT)
        datetimes = [
            (date_rouge + " 06:00:00", True),
            (date_rouge + " 06:00:01", False),
            (date_rouge + " 23:59:59", True),
            (after_date_rouge + " 00:00:00", True),
            (after_date_rouge + " 00:00:01", True),
            (after_date_rouge + " 05:59:59", True)
        ]
        ok = False
        for dt, off in datetimes:
            mydate = datetime.strptime(dt, self.DATETIME_STR_FORMAT)
            hours_range = contract.get_hours_ranges(now=None, attime=mydate)
            # print("For dt=", dt, "Hours Range:", hoursRange, file=sys.stderr)
            start = hours_range.time_start.strftime(self.DATETIME_STR_FORMAT)
            self.assertEqual(start, date_rouge + " 06:00:00", "Wrong timeStart")
            end = hours_range.timeout.strftime(self.DATETIME_STR_FORMAT)
            self.assertEqual(end, after_date_rouge + " 06:00:00", "Wrong timeout")
            inoffpeak, range_end, cost = hours_range.check_range(mydate)
            self.assertEqual(inoffpeak, off, "In off-peak for " + dt)
            if inoffpeak:
                self.assertEqual(cost, 0.3, "cost for " + dt)
            else:
                self.assertEqual(cost, 0.6,  "cost for " + dt)
            if not ok: # Test only once
                ok = True
                # test checkRange() when occure timeout
                clock = after_date_rouge + " 07:00:00"
                mydate = datetime.strptime(clock, self.DATETIME_STR_FORMAT)
                inoffpeak, range_end, cost = hours_range.check_range(mydate)
                range_end = range_end.strftime(self.DATETIME_STR_FORMAT)
                self.assertFalse(inoffpeak)
                self.assertEqual(range_end, after_date_rouge + " 22:00:00", "Wrong range end")
                self.assertLess(cost, 0.6,  "cost for " + clock)
                # test checkRange() when occure timeStart
                mydate = datetime.strptime(
                    before_date_rouge + " 23:00:00",
                    self.DATETIME_STR_FORMAT
                )
                inoffpeak, range_end, cost = hours_range.check_range(mydate)
                range_end = range_end.strftime(self.DATETIME_STR_FORMAT)
                self.assertTrue(inoffpeak, "In off-peak of 23:00:00")
                self.assertEqual(range_end, date_rouge + " 06:00:00", "off-peak range end")
                self.assertLess(cost, 0.3, "off-peak price red")

if __name__ == '__main__':
    unittest.main()
