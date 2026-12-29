from copy import deepcopy
import unittest
from change_plan import preview
IP="192.168.1.2"
RULE={"active":True,"ipAddress":IP,"externalPort":{"start":55000,"end":55000},
      "localPort":{"start":55000,"end":55000},"protocol":"UDP"}
DATA={"devices":[{"ipAddress":IP,"connected":True,"id":9,"macAddress":"02:00:00:00:00:01"}],
      "reservation":{"active":True,"rules":[{"ipAddress":IP,"deviceId":9,"macAddress":"02:00:00:00:00:01"}]},
      "forwarded":{"active":True,"rules":[RULE]},"upnp":[]}
PLAN={"kind":"add_static_forward","lan_ipv4":IP,"external_port":55000,"internal_port":55000,"protocol":"UDP"}

class Tests(unittest.TestCase):
    def test_idempotent_and_readonly(self):
        value=preview(DATA,PLAN)
        self.assertEqual(value["status"],"already_configured")
        self.assertFalse(value["changes_applied"])
        self.assertEqual(value["before"]["matching_static_rules"],1)
    def test_existing_conflict_and_reservation(self):
        x=deepcopy(DATA)
        x["reservation"]["rules"]=[]
        x["forwarded"]["rules"][0]["ipAddress"]="192.168.1.9"
        p=preview(x,PLAN)
        self.assertEqual(p["status"],"review")
        self.assertEqual(len(p["before"]["conflicting_rules"]),1)
        self.assertEqual(len(p["warnings"]),2)
    def test_explicit_scope_and_invalid_inputs(self):
        with self.assertRaises(ValueError): preview(DATA,dict(PLAN,lan_ipv4="192.0.2.9"))
        with self.assertRaises(ValueError): preview(DATA,dict(PLAN,external_port=True))
