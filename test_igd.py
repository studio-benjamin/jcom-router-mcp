import unittest
from unittest.mock import Mock
from xml.etree.ElementTree import fromstring
from igd import IGD, parse
from jcom_router import apply_temporary

def mapping(lease, description="jcom-router-mcp-UDP-55000"):
    return fromstring(f"<m><NewInternalClient>192.168.1.2</NewInternalClient><NewInternalPort>55000</NewInternalPort><NewPortMappingDescription>{description}</NewPortMappingDescription><NewLeaseDuration>{lease}</NewLeaseDuration></m>")

def router(state):
    x=IGD.__new__(IGD)
    x.local="192.168.1.2"
    x.get=Mock(side_effect=state)
    x.send=Mock()
    return x

class Tests(unittest.TestCase):
    def test_verify_add(self):
        x=router([None,mapping(298)])
        self.assertEqual(x.add_mapping(55000,"UDP",55000,300)["remaining_seconds"],298)
        x.send.assert_called_once()
    def test_rollback_lease_zero(self):
        x=router([None,mapping(0),None])
        with self.assertRaisesRegex(RuntimeError,"取り消し"):
            x.add_mapping(55000,"UDP",55000,300)
        self.assertEqual([c.args[0] for c in x.send.call_args_list],["AddPortMapping","DeletePortMapping"])
    def test_no_overwrite_or_foreign_delete(self):
        x=router([mapping(300,"someone-else"),mapping(300,"someone-else")])
        with self.assertRaises(RuntimeError): x.add_mapping(55000,"UDP",55000,300)
        with self.assertRaises(RuntimeError): x.remove_own_mapping(55000,"UDP")
        x.send.assert_not_called()
    def test_remove_own(self):
        x=router([mapping(300),None])
        self.assertTrue(x.remove_own_mapping(55000,"UDP")["verified"])
        x.send.assert_called_once()
    def test_protected_calls(self):
        with self.assertRaises(ValueError): apply_temporary(None,port=55000,protocol="UDP",internal_port=55000,seconds=300,confirm=False)
        with self.assertRaises(RuntimeError): parse(b"<!DOCTYPE lol [ <!ENTITY d 'bad'> ]><doc>&d;</doc>")

if __name__=="__main__":
    unittest.main()
