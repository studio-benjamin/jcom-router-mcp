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
        self.assertEqual(output["settings"], {"format_unavailable": True, "active": False, "count": 1, "trust_summary": None})

    def test_unchanged_day_order(self):
        row = dict(id=5, active=True, type="site", name="https://example.invalid",
                   schedule={"always": False, "day": ["sun", "mon"], "time": {"start": "10:00", "end": "24:00"}})
        change = dict(kind="schedule_managed_site", rule_id=5, days=["mon", "sun"],
                      start_time="10:00", end_time="24:00")
        result = preview_setting(Mock(return_value=dict(active=True, rules=[row])), change, "2.1.5")
        self.assertEqual(result["status"], "already_configured")
        self.assertNotIn("example.invalid", json.dumps(result))

    def test_invalid_creations_do_not_read(self):
        request = Mock()
        site = dict(kind="add_managed_site", site_type="site", rule_name="https://example.invalid", always=True)
        service = dict(kind="add_managed_service", rule_name="test", protocol="TCP",
                       start_port=20, end_port=21, always=True)
        for bad in (dict(site, always=1), dict(site, days=["fri"]), dict(site, rule_name="https://user@example.invalid"),
                    dict(site, rule_name="https://example.invalid/?token=sensitive"),
                    dict(site, site_type="keyword"), dict(service, start_port=False),
                    dict(service, end_port=1), dict(service, end_port=65536), dict(service, protocol="other")):
            with self.assertRaises(ValueError):
                preview_setting(request, bad, "2.1.5")
        request.assert_not_called()

    def test_existing_service_range_and_capacity(self):
        row = dict(id=7, name="other", active=True, protocol="tcp", startPort=20, endPort=23,
                   schedule={"always": True})
        service = dict(kind="add_managed_service", rule_name="new", protocol="TCP/UDP",
                       start_port=23, end_port=25, always=True)
        for table in (dict(active=True, maxRules=4, rules=[row]), dict(active=True, maxRules=0, rules=[]),
                      dict(active=False, maxRules=4, rules=[]), dict(active=True, rules=[])):
            with self.assertRaises(ValueError):
                preview_setting(Mock(return_value=table), service, "2.1.5")

    def test_device_mode_is_not_changed(self):
        request = Mock(return_value=dict(active=True, maxRules=3, type="block", devices=[]))
        with self.assertRaises(ValueError):
            preview_setting(request, dict(kind="add_managed_device", effect="block", lan_ipv4="192.168.1.8",
                                          always=True), "2.1.5")
        request.assert_called_once_with("/security/managedDevices", auth=True)

    def test_new_rule_verification(self):
        from parental import verify_add
        body = {"name": "test", "active": True}
        existing = {"id": 9, "name": "previous"}
        original = dict(active=True, rules=[existing])
        added = dict(body, id=10)
        self.assertTrue(verify_add(original, dict(original, rules=[added, existing]), "rules", body))
        for rows in ([added], [added, added], [dict(added, id=9), existing],
                     [dict(added, active=1), existing], [added, dict(existing, name="different")]):
            self.assertFalse(verify_add(original, dict(original, rules=rows), "rules", body))
