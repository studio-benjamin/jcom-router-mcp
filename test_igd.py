import io
import unittest
from urllib.error import HTTPError
from unittest.mock import Mock
from xml.etree.ElementTree import fromstring
from igd import ENV, SERVICES, IGD, parse
from jcom_router import apply_temporary

def mapping(lease, description="jcom-router-mcp-UDP-55000"):
    return fromstring(f'<s:Envelope xmlns:s="{ENV}"><s:Body><u:GetSpecificPortMappingEntryResponse xmlns:u="{SERVICES[0]}">'
                      f"<NewEnabled>1</NewEnabled><NewInternalClient>192.168.1.2</NewInternalClient><NewInternalPort>55000</NewInternalPort><NewPortMappingDescription>{description}</NewPortMappingDescription><NewLeaseDuration>{lease}</NewLeaseDuration>"
                      "</u:GetSpecificPortMappingEntryResponse></s:Body></s:Envelope>")

def router(state):
    x=IGD.__new__(IGD)
    x.local="192.168.1.2"
    x.service = SERVICES[0]
    x.get=Mock(side_effect=state)
    x.send = Mock(side_effect=lambda action, args: fromstring(
        f'<s:Envelope xmlns:s="{ENV}"><s:Body><u:{action}Response xmlns:u="{SERVICES[0]}"/>'
        '</s:Body></s:Envelope>'))
    return x

class Tests(unittest.TestCase):
    def test_absence_requires_unambiguous_soap_fault(self):
        x = IGD.__new__(IGD)
        x.local, x.service, x.control = "192.168.1.2", SERVICES[0], "http://192.168.1.1/control"
        x.opener = Mock()
        raw = f"""<s:Envelope xmlns:s="{ENV}"><s:Body><s:Fault><detail>
            <UPnPError xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>714</errorCode></UPnPError>
            </detail></s:Fault></s:Body></s:Envelope>"""
        duplicate = raw.replace("</UPnPError>", "<errorCode>501</errorCode></UPnPError>")
        for status, body in ((500, "<errorCode>714</errorCode>"), (500, duplicate), (404, raw)):
            x.opener.open.side_effect = HTTPError(x.control, status, "", {}, io.BytesIO(body.encode()))
            with self.assertRaises(RuntimeError):
                x.add_mapping(55000, "UDP", 55000, 300)
            self.assertTrue(x.opener.open.side_effect.closed)
            x.opener.open.assert_called_once()
            x.opener.open.reset_mock()
        x.opener.open.side_effect = HTTPError(x.control, 500, "", {}, io.BytesIO(raw.encode()))
        self.assertIsNone(x.get(55000, "UDP"))
        self.assertTrue(x.opener.open.side_effect.closed)

    def test_verify_add(self):
        x=router([None,mapping(298)])
        self.assertEqual(x.add_mapping(55000,"UDP",55000,300)["remaining_seconds"],298)
        x.send.assert_called_once()
    def test_rollback_lease_zero(self):
        x=router([None,mapping(0),mapping(0),None])
        with self.assertRaisesRegex(RuntimeError,"取り消し"):
            x.add_mapping(55000,"UDP",55000,300)
        self.assertEqual([c.args[0] for c in x.send.call_args_list],["AddPortMapping","DeletePortMapping"])
    def test_rollback_rechecks_target_and_deadline(self):
        for replacement in (mapping(0, "other"), mapping(100), None, RuntimeError("timeout")):
            x = router([None, mapping(0), replacement])
            with self.assertRaisesRegex(RuntimeError, "無期限"):
                x.add_mapping(55000, "UDP", 55000, 300)
            self.assertEqual([c.args[0] for c in x.send.call_args_list], ["AddPortMapping"])
        x = router([None, mapping(0), mapping(0)])
        with unittest.mock.patch("igd.time.monotonic", side_effect=[59, 60]):
            with self.assertRaisesRegex(RuntimeError, "無期限"):
                x.add_mapping(55000, "UDP", 55000, 300, deadline=60)
        x.send.assert_called_once()

    def test_no_overwrite_or_foreign_delete(self):
        x=router([mapping(300,"someone-else"),mapping(300,"someone-else")])
        with self.assertRaises(RuntimeError): x.add_mapping(55000,"UDP",55000,300)
        with self.assertRaises(RuntimeError): x.remove_own_mapping(55000,"UDP")
        x.send.assert_not_called()
    def test_remove_own(self):
        x=router([mapping(300),None])
        self.assertTrue(x.remove_own_mapping(55000,"UDP")["verified"])
        x.send.assert_called_once()
    def test_ambiguous_identity_blocks_delete_and_rollback(self):
        for tag in ("NewInternalClient", "NewInternalPort", "NewPortMappingDescription", "NewLeaseDuration"):
            entry = mapping(0)
            entry[0][0].append(fromstring(f"<{tag}>other</{tag}>"))
            x = router([entry])
            with self.assertRaises(RuntimeError):
                x.remove_own_mapping(55000, "UDP")
            x.send.assert_not_called()
            x = router([None, entry])
            with self.assertRaises(RuntimeError):
                x.add_mapping(55000, "UDP", 55000, 300)
            x.send.assert_called_once()

    def test_wrong_ack_cannot_verify_change(self):
        x = router([None, mapping(298)])
        x.send.side_effect = [mapping(298)]
        with self.assertRaisesRegex(RuntimeError, "再送せず"):
            x.add_mapping(55000, "UDP", 55000, 300)
        self.assertEqual(x.get.call_count, 2)
        x.send.assert_called_once()

    def test_lost_response_reads_once_without_retry(self):
        for add in (True, False):
            x = router([None, mapping(290)] if add else [mapping(290), None])
            x.send.side_effect = RuntimeError("private-label")
            with self.assertRaisesRegex(RuntimeError, "再送せず"):
                if add:
                    x.add_mapping(55000, "UDP", 55000, 300)
                else:
                    x.remove_own_mapping(55000, "UDP")
            self.assertEqual(x.get.call_count, 2)
            x.send.assert_called_once()

    def test_protected_calls(self):
        with self.assertRaises(ValueError): apply_temporary(None, {}, {}, None, confirm=False)
        with self.assertRaises(RuntimeError): parse(b"<!DOCTYPE lol [ <!ENTITY d 'bad'> ]><doc>&d;</doc>")

if __name__=="__main__":
    unittest.main()
