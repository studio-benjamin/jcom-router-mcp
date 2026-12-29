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
