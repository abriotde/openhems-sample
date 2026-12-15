#!/usr/bin/env python3
"""
Check common functionnality
 of openhems.modules.energy_strategy.offpeak_strategy.OffPeakStrategy
"""

import sys
import unittest
from datetime import datetime
from pathlib import Path
import logging
import io
import contextlib
# pylint: disable=wrong-import-position
# pylint: disable=import-error
ROOT_PATH = Path(__file__).parents[1]
sys.path.append(str(ROOT_PATH / "src"))
from openhems.modules.network.driver.fake_network import FakeNetwork
from openhems.modules.util import (
    NotificationManager, MessageHistory,
    HoursRanges,Time,
    CastUtililty,
    CastException, ConfigurationManager
)

stdout_handler = logging.StreamHandler(stream=sys.stdout)
logging.basicConfig(
    level=logging.ERROR,
    format='[%(asctime)s] {%(filename)s:%(lineno)d} %(levelname)s - %(message)s',
    handlers=[stdout_handler]
)
logger = logging.getLogger(__name__)


class TestUtilModule(unittest.TestCase):
    """
    Check common functionnality of util module (openhems.modules.util)
    """

    def test_configurations_manager(self):
        """
        Test default values/overridden/singleton/unknown key
        """
        # print("test_configurationsManager()")
        configurator = ConfigurationManager(logger)

        # Test default values
        value = configurator.get("api.url")
        self.assertEqual(value, 'http://192.168.1.202:8123/api')
        value = configurator.get("server.logfile")
        self.assertEqual(value, '')

        # Test overriden configurations values
        configurator.add_yaml_config(ROOT_PATH / 'tests/data/openhems_testutil.yaml')
        value = configurator.get("server.logfile")
        self.assertEqual(value, '')

        # print("Configuration: ", configurator)
        cur_folder = Path(__file__).parents[0]
        saved_file = cur_folder / 'data/openhems_test_save.tmp.yaml'
        if saved_file.exists():
            saved_file.unlink()
        configurator.save(saved_file)
        reference_file = cur_folder / 'data/openhems_test_save.yaml'
        with open(reference_file, encoding="utf-8") as f1, \
                open(saved_file, encoding="utf-8") as f2:
            self.assertListEqual( list(f1), list(f2) )

        # Test Invalid key
        value = configurator.get("toto")
        self.assertIsNone(value)

        # Test ConfigurationManager.toTree()
        conf = {
            "key0.toto":"alpha",
            "key0.key1":123,
            "al":[1,2,3]
        }
        new_dict = ConfigurationManager.to_tree(conf)
        self.assertEqual("{'al': [1, 2, 3], 'key0': {'key1': 123, 'toto': 'alpha'}}",str(new_dict))

    def test_cast_utility(self):
        """
        Test Cast
        """
        # print("test_castUtility()")
        # Cast Str => Int
        value = CastUtililty.to_type('int', '2')
        self.assertEqual(value, 2)
        with self.assertRaises(CastException) as _:
            value = CastUtililty.to_type('int', 'unavailable')

        # Str => Bool
        value = CastUtililty.to_type('bool', '1')
        self.assertEqual(value, True)
        value = CastUtililty.to_type('bool', '0')
        self.assertEqual(value, False)
        # Int => Bool
        value = CastUtililty.to_type('bool', 3)
        self.assertEqual(value, True)
        value = CastUtililty.to_type('bool', 0)
        self.assertEqual(value, False)

    # pylint: disable=invalid-name
    def test_check_range(self):
        """
        Test range system.
        Init from different kind off-peak range and test some off-peak hours.
        """
        # print("test_checkRange")
        # Check range contains midnight
        offpeakRange = HoursRanges([["22:00:00","06:00:00"]])
        # Check for sensitive time for midnight
        in_offpeak_range, _, _ = offpeakRange.check_range(
            datetime(2024, 7, 11, 23, 00, 00)
        )
        self.assertTrue(in_offpeak_range)
        # Check for not o'clock time
        in_offpeak_range, range_end, _ = offpeakRange.check_range(
            datetime(2024, 7, 11, 6, 30, 00)
        )
        self.assertFalse(in_offpeak_range)
        self.assertEqual(range_end.strftime("%H%M%S"), "220000")

        # Check for 2 ranges
        offpeakRange = HoursRanges(
            [["10:00:00","11:30:00"],["14:00:00","16:00:00"]]
        )
        in_offpeak_range, range_end, _ = offpeakRange.check_range(
            datetime(2024, 7, 11, 15, 00, 00)
        )
        self.assertTrue(in_offpeak_range)
        self.assertEqual(range_end.strftime("%H%M%S"), "160000")
        in_offpeak_range, range_end, _ = offpeakRange.check_range(
            datetime(2024, 7, 11, 23, 00, 00)
        )
        self.assertFalse(in_offpeak_range)
        self.assertEqual(range_end.strftime("%H%M%S"), "100000")
        # Check in middle of 2 range
        in_offpeak_range, range_end, _ = offpeakRange.check_range(
            datetime(2024, 7, 11, 12, 34, 56)
        )
        self.assertFalse(in_offpeak_range)
        self.assertEqual(range_end.strftime("%H%M%S"), "140000")

        offpeakRange = HoursRanges([
            "22h-06h",
            ["06h-10h",  0.12],
            [Time("10:00:00"), Time("12:00:00"), 0.2],
            ["12h","16h", 0.13],
            ["16h00","20h00"]
        ])
        outRange = offpeakRange.ranges
        self.assertEqual(outRange,[
            [Time(60000), Time(100000),  0.12],
            [Time(100000), Time(120000), 0.2],
            [Time(120000), Time(160000), 0.13],
            [Time(160000), Time(200000), 0.0],
            [Time(200000), Time(220000), 0.15],
            [Time(220000), Time(60000), 0.0]
        ]
        )


    def test_notify_manager(self):
        """
        Test NotificationManager class.
        """
        # For 64 notifications, should output 3 lines:
        #   FakeNetwork.notify(A test message.)
        #   FakeNetwork.notify("A test message." occured 7 more times)
        #   FakeNetwork.notify("A test message." occured 56 more times)
        f = io.StringIO()
        with contextlib.redirect_stdout(f):
            network_updater = FakeNetwork()
            notificator = NotificationManager(network_updater, logger)
            fakeMessage = "A test message."
            # notificator.notify(fakeMessage)
            for _ in range(MessageHistory.COMPACT_SIZE*MessageHistory.COMPACT_SIZE):
                notificator.notify(fakeMessage)
            notificator.notify(fakeMessage)
            notificator.loop()
        output = f.getvalue().strip()
        length = len(output.split('\n'))
        self.assertTrue(length==3)

if __name__ == '__main__':
    unittest.main()
