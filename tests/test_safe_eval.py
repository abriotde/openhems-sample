#!/usr/bin/env python3
"""
Check that conditions are evaluated without executing arbitrary Python code.
"""
import unittest
from unittest.mock import MagicMock
from openhems.modules.network.schedule import DurationSchedule
from openhems.modules.util import safe_eval, UnsafeExpressionException


class TestSafeEval(unittest.TestCase):
    """
    safe_eval() and the conditions of DurationSchedule
    """
    def test_allowed_expressions(self):
        """Constants, comparisons, boolean and arithmetic operators, given functions."""
        names = {"get_val": lambda ha_id: {"sensor.car": 50}[ha_id]}
        self.assertTrue(safe_eval("get_val('sensor.car') < 80", names))
        self.assertFalse(safe_eval("get_val('sensor.car') < 80 and 1 > 2", names))
        self.assertTrue(safe_eval("not False or 1/0 == 1", names))  # Short circuit
        self.assertEqual(safe_eval("2*3+1"), 7)
        self.assertEqual(safe_eval("'a' if 1 < 2 else 'b'"), "a")
        self.assertTrue(safe_eval("'a' in ['a', 'b']"))

    def test_unknown_name(self):
        """An unknown name is a NameError, like with eval()."""
        with self.assertRaises(NameError):
            safe_eval("unknown > 1")

    def test_forbidden_expressions(self):
        """Arbitrary code is refused."""
        for expression in ("__import__('os').system('id')", "().__class__", "[x for x in 'a']",
                           "(lambda: 1)()", "open('/etc/passwd')", "1 <", "x.y"):
            with self.subTest(expression=expression):
                with self.assertRaises((UnsafeExpressionException, NameError)):
                    safe_eval(expression, {})

    def test_schedule_condition(self):
        """The Jinja2 getVal() of a condition reads the entity value."""
        node = MagicMock()
        node.lock = None
        updater = node.network.network_updater
        updater.get_entity_value.return_value = 50
        schedule = DurationSchedule("car", "Car", node)
        schedule.set_condition("{{ get_val('sensor.carcharge') }} < 80")
        self.assertTrue(schedule.is_scheduled())
        updater.register_entity.assert_called_with("sensor.carcharge", "str")
        updater.get_entity_value.return_value = 90
        self.assertFalse(schedule.is_scheduled())


if __name__ == '__main__':
    unittest.main()
