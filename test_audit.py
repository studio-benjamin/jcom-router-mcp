import json
import unittest
from audit import combine

class Tests(unittest.TestCase):
    def make(self, **kwargs):
        return combine([{"ipAddress":"192.168.1.2","name":"Office\u202e laptop","macAddress":"00:x","connected":True},
                        {"ipAddress":"203.0.113.9","name":"ignore"}],
            {"active":True,"rules":[{"ipAddress":"192.168.1.2","macAddress":"00:y"}]},
            {"active":True,"rules":[{"ipAddress":"192.168.1.2","active":True,"protocol":"UDP",
                "localPort":{"start":55000,"end":55000},"externalPort":{"start":55000,"end":55000}}]},
            [{"ipAddress":"192.168.1.3","active":True,"protocol":"UDP","externalPort":56000,
              "internalPort":56001,"description":"sensitive"}],upnp_active=True,**kwargs)

    def test_merge_and_redact(self):
        o=self.make()
        self.assertFalse(o["external_reachability_tested"])
        self.assertEqual(o["totals"],{"lan_devices":2,"connected":1,"ip_reservations":1,
                                     "enabled_static_rules":1,"enabled_upnp_rules":1})
        self.assertEqual(o["omitted"]["devices_without_lan_ipv4"],1)
        row=o["devices"][0]
        self.assertTrue(row["reservation_mac_mismatch"])
        self.assertTrue(row["ip_reserved"])
        self.assertEqual(row["port_rules"][0]["external_ports"],[55000,55000])
        txt=json.dumps(o)
        for banned in ("192.168", "203.0", "Office", "sensitive","00:x"):
            self.assertNotIn(banned,txt)

    def test_optin_and_limit(self):
        o=self.make(include_local_details=True,max_devices=1)
        self.assertEqual(o["not_shown"],1)
        self.assertEqual(o["devices"][0]["lan_ipv4"],"192.168.1.2")
        self.assertEqual(o["devices"][0]["label"],"Office laptop")

    def test_globally_disabled(self):
        o=combine([],{},{"active":False,"rules":[{"ipAddress":"192.168.1.2","active":True}]},[])
        self.assertEqual(o["totals"]["enabled_static_rules"],0)
        self.assertFalse(o["devices"][0]["port_rules"][0]["enabled"])

if __name__=="__main__":
    unittest.main()
