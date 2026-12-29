import json
import unittest
from unittest.mock import Mock

from docsis import read_docsis, read_mta
from setting_preview import preview_setting


class Tests(unittest.TestCase):
    def test_channels_and_errors(self):
        data = {"downstream": [{"channel": "3", "powerLevel": "-2.4", "snrLevel": 36,
                                "frequency": "120 MHz", "modulation": "256QAM", "secret": "private"},
                               {"channel": 4, "powerLevel": False, "snrLevel": "private"}],
                "errorCodewords": [{"correctable": "123", "uncorrectable": 0},
                                   {"correctable": -1, "uncorrectable": "private"}],
                "upstream": [{"powerLevel": "44", "bandwidth": "6.4 MHz", "modulation": "private"}]}
        report = read_docsis(Mock(side_effect=[data, {"ds": "In Progress", "us": "private"},
                                              {"initialFrequency": 85}]))
        self.assertNotIn("private", json.dumps(report))
        first, second = report["downstream"]
        self.assertEqual((first["correctable"], first["uncorrectable"], first["power_dbmv"]), (123, 0, -2.4))
        self.assertIsNone(second["power_dbmv"])
        self.assertIsNone(second["correctable"])
        self.assertEqual(report["upstream"][0]["bandwidth"], "6.4 MHz")
        self.assertEqual(report["initial_frequency_mhz"], 85)
        self.assertIsNone(report["procedure"]["us"])

    def test_misaligned_counts_and_partial_failure(self):
        data = {"downstream": [{"channel": 1}, {"channel": 2}], "upstream": [],
                "errorCodewords": [{"uncorrectable": 2}]}
        report = read_docsis(Mock(side_effect=[data, RuntimeError("private"), {"initialFrequency": 90000000}]))
        self.assertIn("errorCodewords", report["unavailable"])
        self.assertIn("docsis_initial_procedure_get", report["unavailable"])
        self.assertIsNone(report["initial_frequency_mhz"])
        self.assertTrue(all(r["uncorrectable"] is None for r in report["downstream"]))

    def test_duplicate_lines_and_invalid_boolean(self):
        lines = [{"lineno": 0, "hookState": True}, {"lineno": 0, "hookState": False},
                 {"lineno": 1, "hookState": 1}]
        report = read_mta(Mock(side_effect=[lines, RuntimeError("private")]))
        self.assertEqual(report["lines"], {"1": None, "2": None})
        self.assertEqual(len(report["unavailable"]), 2)

    def test_frequency_input(self):
        req = Mock(return_value={"initialFrequency": 85})
        for invalid in (True, None, 84, 1003, "100", 99.9):
            with self.assertRaises(ValueError):
                preview_setting(req, {"kind": "initial_frequency", "frequency_mhz": invalid}, "2.1.5")
        req.assert_not_called()
        for mhz, status in ((85, "already_configured"), (1002, "preview_only")):
            result = preview_setting(req, {"kind": "initial_frequency", "frequency_mhz": mhz}, "2.1.5")
            self.assertEqual(result["status"], status)

    def test_unknown_frequency_shape_blocks(self):
        for data in ({"initialFrequency": 85000000}, {"initialFrequency": 85, "extra": True}, []):
            with self.assertRaises(RuntimeError):
                preview_setting(Mock(return_value=data), {"kind": "initial_frequency", "frequency_mhz": 100},
                                "2.1.5")
