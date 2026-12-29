import json
from unittest import TestCase
from unittest.mock import Mock

from inventory import read_panel
from setting_preview import preview_setting


class Tests(TestCase):
    def test_reject_ambiguous_selectors_and_times(self):
        base = dict(kind="schedule_managed_site", rule_id=1, days=["mon"], start_time="12:00", end_time="13:00")
        request = Mock()
        for bad in (dict(rule_id=True), dict(rule_id=-1), dict(days=[]), dict(days=["mon", "mon"]),
                    dict(days=[{}]), dict(days="mon"), dict(start_time="22:30"), dict(end_time="25:00"),
                    dict(end_time="12:00"), dict(end_time="10:00"), dict(active=True),
                    dict(kind="delete_managed_site"), dict(rule_id="../")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview_setting(request, dict(base, **bad), "2.1.5")
        request.assert_not_called()

    def test_duplicate_or_missing_ids(self):
        row = dict(id=1, active=True, type="keyword", name="private-label", schedule={"always": True})
        for rows in ([row, row], [], [dict(row, id=True)], [dict(row, id=2)], [dict(row, schedule={})]):
            req = Mock(return_value=dict(rules=rows, active=True))
            with self.assertRaises(ValueError):
                preview_setting(req, dict(kind="delete_managed_site", rule_id=1), "2.1.5")
            req.assert_called_once_with("/security/managedSite", auth=True)

    def test_unsupported_shape_has_safe_summary(self):
        raw = dict(active=False, rules=[{"name": "private-label", "privateKeyName": "enabled"}])
        output = read_panel(Mock(return_value=raw), "managed_sites_get")
        self.assertEqual(output["settings"], {"format_unavailable": True, "active": False, "count": 1})

    def test_unchanged_day_order(self):
        row = dict(id=5, active=True, type="site", name="https://example.invalid",
                   schedule={"always": False, "day": ["sun", "mon"], "time": {"start": "10:00", "end": "24:00"}})
        change = dict(kind="schedule_managed_site", rule_id=5, days=["mon", "sun"],
                      start_time="10:00", end_time="24:00")
        result = preview_setting(Mock(return_value=dict(active=True, rules=[row])), change, "2.1.5")
        self.assertEqual(result["status"], "already_configured")
        self.assertNotIn("example.invalid", json.dumps(result))
