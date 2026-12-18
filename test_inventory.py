import unittest
from unittest.mock import Mock
from inventory import CATALOG,CATEGORIES,list_reads,read_panel,summarize_value

class Tests(unittest.TestCase):
    def test_complete_fixed_catalog(self):
        self.assertEqual(len(CATALOG),60)
        self.assertEqual(len(CATEGORIES),7)
        self.assertIn("led_get",[x["name"] for x in list_reads("system")["operations"]])
    def test_redaction(self):
        v=summarize_value({"active":True,"account":{"password":"secret", "username":"fake"},
          "profiles":[{"ssid":"work","mode":"enabled","threshold":1234,"location":"abc"}],
          "macAddress":"00","token":"abc","serial":"1234"})
        self.assertEqual(v,{"active":True,"account":{},"profiles":{"count":1,"sample_shape":
             {"mode":"enabled","threshold":{"type":"number"},"location":{"type":"text"}}}})
    def test_fixed_path(self):
        request=Mock(return_value={"active":True})
        with self.assertRaises(ValueError): read_panel(request,"/arbitrary")
        request.assert_not_called()
        self.assertEqual(read_panel(request,"upnp_get")["settings"],{"active":True})
        request.assert_called_once_with("/service/upnp",auth=True,allow_list=True)
