"""Synthetic routing, no public sessions or outbound connections."""

import io
import json
import os
import socket
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import openblive_room as studio
import push_route
from bili_room import RoomError

EDGE = "edge.bilivideo.com"
ALT = "other.bilibili.com"


def endpoint(host, key, suffix="/live-bvc/"):
    return {"protocol": "rtmp", "addr": f"rtmp://{host}{suffix}", "code": key}


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.stream = {"rtmp1": endpoint(EDGE, "primary-secret"), "endpoints": []}
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = home
        self.enterContext(
            patch.dict(os.environ, APPDATA=str(home), BILILIVE_CONFIG_HOME=str(home))
        )
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.lookup = self.enterContext(patch("socket.getaddrinfo"))
        self.enterContext(patch("push_route.time.sleep"))
        self.unavailable = set()

        def query(host, port, family, kind):
            self.assertEqual(kind, socket.SOCK_STREAM)
            if host in self.unavailable:
                raise socket.gaierror(11001, "sensitive raw exception")
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.2", 0))]

        self.lookup.side_effect = query

    def tearDown(self):
        self.assertNotRegex(self.output.getvalue(), "secret|raw exception|rtmp://")

    def hosts(self):
        return [a.args[0] for a in self.lookup.call_args_list]

    def test_use_assigned_when_resolvable(self):
        self.assertEqual(
            studio.select_endpoint(self.stream),
            ("rtmp://" + EDGE + "/live-bvc/", "primary-secret"),
        )
        self.assertEqual(self.hosts(), [EDGE])

    def test_11001_alternate_keeps_own_code(self):
        self.unavailable.add(EDGE)
        self.stream["endpoints"] = [
            self.stream["rtmp1"],
            None,
            endpoint("localhost", "secret"),
            endpoint(ALT, "alternate-secret"),
        ]
        self.assertEqual(
            studio.select_endpoint(self.stream),
            ("rtmp://" + ALT + "/live-bvc/", "alternate-secret"),
        )
        self.assertEqual(self.hosts(), [EDGE, ALT])

    def test_11001_default_uses_same_path_and_current_code(self):
        self.unavailable.add(EDGE)
        self.stream["rtmp1"]["addr"] = "rtmp://" + EDGE + ":1935/live-bvc"
        self.assertEqual(
            studio.select_endpoint(self.stream),
            (push_route.DEFAULT_URL.rstrip("/"), "primary-secret"),
        )
        self.assertEqual(self.hosts(), [EDGE, push_route.DEFAULT_HOST])

    def test_transient_11001(self):
        self.lookup.side_effect = [
            socket.gaierror(11001, "failed"),
            [(socket.AF_INET,)],
        ]
        push_route.check_route()
        self.assertEqual(self.hosts(), [push_route.DEFAULT_HOST] * 2)

    def test_do_not_override_forced_host(self):
        self.unavailable.add(EDGE)
        self.stream["endpoints"] = [endpoint(ALT, "secret")]
        with self.assertRaisesRegex(RoomError, "DNS"):
            studio.select_endpoint(self.stream, self.stream["rtmp1"]["addr"])
        self.assertEqual(self.hosts(), [EDGE, EDGE])

    def test_no_tls_downgrade_or_custom_path_rewrite(self):
        self.unavailable.add(EDGE)
        for url in (f"rtmps://{EDGE}/live-bvc/", f"rtmp://{EDGE}/custom/"):
            self.stream["rtmp1"]["addr"] = url
            with self.assertRaisesRegex(RoomError, "DNS"):
                studio.select_endpoint(self.stream)
        self.assertEqual(self.hosts(), [EDGE] * 4)

    def test_untrusted_address_never_queried(self):
        for host in [
            "outside.org",
            "bad@" + EDGE,
            "evil.com\\." + EDGE,
            EDGE + ":99999",
            EDGE + "?secret",
        ]:
            with self.assertRaises(RoomError):
                studio.select_endpoint({"rtmp1": endpoint(host, "secret")})
        self.lookup.assert_not_called()

    def test_cancel_interrupts_choice(self):
        with self.assertRaisesRegex(RoomError, "取消"):
            studio.select_endpoint(self.stream, cancelled=lambda: True)
        self.lookup.assert_not_called()

    def test_studio_defaults(self):
        self.assertEqual(push_route.configured_server({}), push_route.DEFAULT_URL)
        self.assertIsNone(
            push_route.configured_server({"force_custom_push_url": False})
        )
        (self.home / "app.json").write_text("{}")
        push_route.diagnose()
        self.assertIn("强制使用", self.output.getvalue())

    def test_cli_and_profile(self):
        config = self.home / "obs-studio" / "basic" / "profiles" / "Show" / "basic.ini"
        config.parent.mkdir(parents=True)
        config.write_text("[Output]\nIPFamily=IPv4\n")
        (self.home / "app.json").write_text(
            json.dumps(
                {
                    "force_custom_push_url": True,
                    "custom_push_url": f"rtmp://{EDGE}/live-bvc/",
                    "token": "secret",
                }
            )
        )
        push_route.diagnose()
        self.assertEqual(self.hosts(), [EDGE])
        self.assertEqual(self.lookup.call_args.args[2], socket.AF_INET)

    def test_auto_default_failure_still_uses_fresh_assignment(self):
        self.unavailable.add(push_route.DEFAULT_HOST)
        studio.check_network(None, report=True)
        self.assertIn("尚未验证推流", self.output.getvalue())
        self.assertEqual(
            self.hosts(), [push_route.DEFAULT_HOST] * 2 + [push_route.API_HOST]
        )
        result = studio.select_endpoint(self.stream)
        self.assertEqual(result, ("rtmp://" + EDGE + "/live-bvc/", "primary-secret"))
        self.assertNotIn(push_route.API_HOST, result[0])

    def test_current_windows_both_fail(self):
        self.unavailable.update([push_route.API_HOST, push_route.DEFAULT_HOST])
        with self.assertRaisesRegex(RoomError, "未申请开播") as exc:
            studio.check_network(None)
        for host in self.unavailable:
            self.assertIn(host, str(exc.exception))

    def test_explicit_server_is_mandatory(self):
        self.unavailable.add(EDGE)
        with self.assertRaisesRegex(RoomError, "指定推流服务器"):
            studio.check_network(self.stream["rtmp1"]["addr"])
        self.assertEqual(self.hosts(), [EDGE, EDGE])

    def test_renamed_obs_profile_and_protocol_mismatch(self):
        profiles = self.home / "obs-studio" / "basic" / "profiles"
        for name, title, protocol in (
            ("Untitled", "Show", "IPv6"),
            ("Show", "old", "IPv4"),
        ):
            profile = profiles / name / "basic.ini"
            profile.parent.mkdir(parents=True)
            profile.write_text(
                f"[General]\nName={title}\n[Output]\nIPFamily={protocol}\n",
                encoding="utf-8-sig",
            )
        self.assertEqual(push_route.obs_family(), socket.AF_INET6)
        self.lookup.side_effect = [socket.gaierror(11001, "error")] * 2 + [
            [(socket.AF_INET,)]
        ]
        with self.assertRaisesRegex(RoomError, "IPv4.*IPv6"):
            studio.check_network(None)

    def test_missing_obs_ini_does_not_force_address_family(self):
        self.assertEqual(push_route.obs_family(), socket.AF_UNSPEC)
        push_route.check_route()
        self.assertEqual(self.lookup.call_args.args[2], socket.AF_UNSPEC)

    def test_slow_resolver_does_not_block(self):
        event = threading.Event()

        def slow(*unused):
            event.wait(2)
            return []

        self.lookup.side_effect = slow
        try:
            self.assertFalse(push_route.resolve(EDGE, socket.AF_INET, 0.02))
            self.assertFalse(event.is_set())
        finally:
            event.set()
