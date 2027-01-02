import io
import json
import socket
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import push_diagnostic as d


class TestNetwork(unittest.TestCase):
    def test_winsock_code(self):
        with patch(
            "socket.getaddrinfo", side_effect=socket.gaierror(11001, "untrusted data")
        ):
            self.assertEqual(d.system(d.PUSH), ("错误11001", ()))

    def test_https_ignores_other_names_and_virtual(self):
        result = {
            "Status": 0,
            "Answer": [
                {"type": 1, "name": "other.test", "data": "8.8.4.4"},
                {"type": 5, "name": d.PUSH + ".", "data": "alias.test."},
                {"type": 1, "name": "alias.test.", "data": "1.1.1.1"},
                {"type": 1, "name": "alias.test", "data": "198.18.0.1"},
            ],
        }
        with patch.object(d, "HTTPSConnection") as http:
            http.return_value.getresponse.return_value = SimpleNamespace(
                status=200, read=lambda _: json.dumps(result)
            )
            self.assertEqual(d.public_https(d.PUSH)[1], ("1.1.1.1",))
            self.assertEqual(http.call_args.args[0], d.SERVER)
            http.return_value.close.assert_called_once()

    def test_only_fixed_names(self):
        with self.assertRaises(ValueError):
            d.public_https("unrelated.invalid")

    def test_no_send_or_nonpublic_probes(self):
        with patch("socket.create_connection") as connect:
            for low in [
                "0.0.0.0",
                "10.0.0.1",
                "198.18.0.2",
                "127.0.0.1",
                "192.168.0.1",
                "169.254.169.254",
                "224.0.0.1",
            ]:
                self.assertIn("未测", d.reach((low,)))
            connect.assert_not_called()
            self.assertEqual(d.reach(("1.1.1.1",)), "可连接")
            connect.assert_called_once_with(("1.1.1.1", 1935), timeout=2)
            conn = connect.return_value.__enter__.return_value
            conn.send.assert_not_called()
            conn.sendall.assert_not_called()

    def test_no_sensitive_output(self):
        buf = io.StringIO()
        with (
            patch.object(d, "system", return_value=("错误11001", ())),
            patch.object(d, "dns_query", return_value=("公网×1", ("1.1.1.1",))),
            patch.object(d, "public_https", return_value=("公网×1", ("1.1.1.1",))),
            patch.object(d, "local_flags", return_value="未匹配"),
            patch.object(d, "reach", side_effect=["未测", "可连接"]),
            redirect_stdout(buf),
        ):
            d.main()
        self.assertNotIn("1.1.1.1", buf.getvalue())
        self.assertIn("应用解析失败", buf.getvalue())
        self.assertIn("11001", buf.getvalue())

    def test_powershell_query(self):
        with (
            patch.object(
                d,
                "os",
                SimpleNamespace(name="nt", environ={"SystemRoot": "C:/Windows"}),
            ),
            patch.object(d.subprocess, "run") as run,
        ):
            run.return_value = SimpleNamespace(returncode=0, stdout=b"1.1.1.1\r\n")
            self.assertEqual(d.dns_query(d.API, True)[1], ("1.1.1.1",))
            self.assertIn("-Server 223.5.5.5", run.call_args.args[0][-1])
            run.return_value = SimpleNamespace(
                returncode=0, stdout=b"ERR_DNS_ERROR_RCODE_NAME_ERROR\r\n"
            )
            self.assertEqual(d.dns_query(d.API, False)[0], "域名不存在")
            self.assertNotIn("-Server", run.call_args.args[0][-1])
