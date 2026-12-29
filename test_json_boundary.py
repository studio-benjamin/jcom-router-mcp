"""Raw JSON at the MCP and router boundaries, with no device access."""
import io
import json
from unittest.mock import Mock, patch

from jcom_router import MAX_RESPONSE_BYTES, Router, mcp
from test_existing_change import CLI, ENABLE, MCP, U, UPNP, MockRouterCase, approval, preview


class JsonBoundaryTests(MockRouterCase):
    corrupt = None

    def transport(self, req, timeout):
        response = super().transport(req, timeout)
        method, path = self.calls[-1]
        if path == U:
            phase = "reply" if method != "GET" else "readback" if self.writes else "before"
            if phase == self.corrupt:
                response.close()
                return io.BytesIO(b'{"success":false,"success":true,"active":true}'
                                  if phase == "reply" else b'{"active":false,"active":true}')
        return response

    def test_invalid_mcp_input_never_dispatches_and_next_line_works(self):
        writer = Mock(return_value={})
        request = json.dumps(dict(approval(), id=1))
        lines = [request.replace('"confirm": true', '"confirm": false, "confirm": true'),
                 *(request.replace('true', token) for token in ('NaN', 'Infinity', '-Infinity', '1e999')),
                 '[' * 3000 + ']' * 3000, '{"jsonrpc":"2.0","id":2,"method":"ping"}']
        output = io.StringIO()
        with patch("sys.stdin", io.StringIO("\n".join(lines))), patch("sys.stdout", output):
            mcp(writers={"apply_existing_change": writer})
        writer.assert_not_called()
        replies = list(map(json.loads, output.getvalue().splitlines()))
        self.assertEqual(len(replies), len(lines))
        for reply in replies[:-1]:
            self.assertIsNone(reply["id"])
            self.assertEqual(reply["error"]["code"], -32600)
        self.assertEqual(replies[-1]["result"], {})

    def test_router_rejects_oversize_valid_prefix_and_ambiguous_values(self):
        router = Router("192.168.1.1")
        limit = b'{}' + b' ' * (MAX_RESPONSE_BYTES - 2)
        with patch.object(router.opener, "open", return_value=io.BytesIO(limit)):
            self.assertEqual(router._request(U), {})
        for raw in (limit + b' ', b'{"nested":[{"a":1,"\\u0061":2}]}',
                    b'{"a":NaN}', b'{"a":Infinity}', b'{"a":1e999}'):
            with patch.object(router.opener, "open", return_value=io.BytesIO(raw)):
                with self.assertRaises(RuntimeError):
                    router._request(U)

    def test_bad_preflight_blocks_write(self):
        self.corrupt = "before"
        result, retry = self.launch(MCP + [ENABLE], preview(UPNP), approval())
        self.assertTrue(result["isError"])
        self.assertTrue(retry["isError"])
        self.assertFalse(self.writes)

    def test_bad_reply_even_with_matching_readback(self):
        self.corrupt = "reply"
        self.after[U] = {"active": True}
        code, result = self.launch(CLI + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertTrue(result["settings_match"])
        self.assertEqual(len(self.writes), 1)

    def test_bad_readback_consumes_ticket(self):
        self.corrupt = "readback"
        _, result, retry = self.launch(MCP + [ENABLE], preview(UPNP), approval(), approval())
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertTrue(retry["isError"])
        self.assertEqual(len(self.writes), 1)
