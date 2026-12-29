import unittest

from inventory import coverage, FRONTEND_ARGUMENTS
from verify_frontend import inspect_bundle

CATALOG = {"wifi": {"POST": ["restore", "edit"]}, "gateway": {"POST": ["restore"]}}
PENDING = {"wifi": {"edit": "未確認"}}
SOURCE = ('restore:function(e){return Object(G["a"])("post","/wifi/restore",{},e)},'
          'restore:function(e,t){return Object(G["a"])("post","/gateway/restore",e,t)},'
          'edit:function(e,t){return Object(G["a"])("post","/wifi/edit",e,t)}')
CALL = ('Object(R["a"])(o,N["a"],function(e,t){var a=t.options,i=t.postData,n=t.interfaceId;'
        'return mt.wifi.form.edit(n,i,a)})')


class Tests(unittest.TestCase):
    def test_order_and_no_execution(self):
        source = SOURCE + CALL + 'throw new Error("private-label");'
        self.assertEqual(inspect_bundle(source, CATALOG, PENDING), {"edit": ["interfaceId", "postData"]})
        self.assertEqual(inspect_bundle(SOURCE, CATALOG, PENDING), {"edit": None})

    def test_reject_drift(self):
        for source in (SOURCE.replace("/wifi/restore", "/gateway/restore"),
                       SOURCE.replace("post", "put"), SOURCE + SOURCE, SOURCE + CALL + CALL,
                       SOURCE + CALL.replace("postData", "privateLabel")):
            with self.assertRaises(ValueError):
                inspect_bundle(source, CATALOG, PENDING)

    def test_names_with_multiple_definitions(self):
        with self.assertRaises(ValueError):
            inspect_bundle(SOURCE, CATALOG, {"wifi": {"restore": "未確認"}})

    def test_pending_only(self):
        pending = {r["name"]: r["frontend_arguments"] for r in coverage(unverified_only=True)["operations"]}
        self.assertEqual(pending, FRONTEND_ARGUMENTS)
        self.assertEqual(pending["ssid_accesscontrol_active"], ["interfaceId", "ssid", "activeData"])
        self.assertEqual(pending["parentalcontrol_filter_delete"], ["categoryId", "filterId"])
        self.assertIsNone(pending["managed_services_trust_computer_delete"])
        self.assertTrue(all("frontend_arguments" not in row for row in coverage()["operations"]
                            if row["status"] != "unverified"))


class UIEvidenceTests(unittest.TestCase):
    store = 'aa01:function(e,t,a){var N=a("7921");' + CALL + '}'
    screen = (',bb02:function(e,t,a){var x=(a("abcd"),a("7921")),y=a("2f62");'
              'Object(y["b"])({EDIT:x["a"],OTHER:x["b"]});this.EDIT({});e.EDIT({})}')
    fields = {"edit": ["interfaceId", "postData"]}

    def test_isolated_imports_and_calls(self):
        from verify_frontend import inspect_ui_calls
        source = self.store + self.screen + ',cc03:function(e,t,a){this.EDIT({})}'
        self.assertEqual(inspect_ui_calls(source, self.fields), {"edit": 2})
        self.assertEqual(inspect_ui_calls(source.replace(".EDIT(", ".OTHER("), self.fields), {"edit": 0})
        for old in ('a("2f62")', 'a("7921")', 'x["a"]', 'y["b"]'):
            self.assertEqual(inspect_ui_calls(self.store + self.screen.replace(old, 'a("ffff")'), self.fields), {})

    def test_ambiguous_or_missing_mapping_source(self):
        from verify_frontend import inspect_ui_calls
        for source in (self.store.replace("7921", "9999"), self.store + "," + self.store,
                       self.store + self.screen.replace("OTHER:", "EDIT:")):
            with self.assertRaises(ValueError):
                inspect_ui_calls(source, self.fields)

    def test_coverage_distinguishes_unmapped_from_unused(self):
        rows = {row["name"]: row for row in coverage(unverified_only=True)["operations"]}
        self.assertEqual(rows["ssid_bandsteering_update"]["mapped_ui_call_sites"], 4)
        self.assertEqual(rows["restartIfList"]["mapped_ui_call_sites"], 0)
        self.assertIsNone(rows["led_update"]["mapped_ui_call_sites"])
        self.assertIsNotNone(rows["led_update"]["frontend_arguments"])
        self.assertIsNone(rows["managed_services_trust_computer_delete"]["mapped_ui_call_sites"])
        self.assertTrue(all("mapped_ui_call_sites" not in r for r in coverage()["operations"]
                            if r["status"] != "unverified"))
