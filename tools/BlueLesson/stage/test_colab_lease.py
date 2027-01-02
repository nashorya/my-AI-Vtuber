"""All tests are offline, including the controller and fake notebook channel."""

import base64
import json
import queue
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from colab_control import run_notebook, verify_card
from colab_kernel import Notebook
from colab_lease import Deferred, Google, Lease
from colab_voice import ColabLink, ColabVoice


class Api:
    project = "test-stage"

    def __init__(self):
        self.rows = {}
        self.deletes = []
        self.calls = []
        self.card = "L4"
        self.credits = 198.0
        self.fail_delete = False

    def inventory(self):
        return {
            "instances": len(self.rows),
            "balance_cu": self.credits,
            "rate_cu_hour": len(self.rows) * 2.73,
        }

    def spec(self):
        return {"accelerator": "L4"}

    def create(self, state):
        self.calls.append(state.copy())
        return {"name": "operations/1"}

    def poll(self, op):
        assert op == "operations/1"
        name = self.calls[0]["name"]
        self.rows[name] = {
            "name": name,
            "runtimeSpec": {"accelerator": self.card},
            "connectionInfo": {"token": "PRIVATE", "url": "https://runtime.invalid"},
        }
        return {"done": True, "response": self.rows[name]}

    def lookup(self, name):
        return self.rows.get(name)

    def release(self, name):
        self.deletes.append(name)
        if self.fail_delete:
            self.fail_delete = False
            raise Deferred("TIMEOUT")
        del self.rows[name]
        self.credits -= 0.1


class Ownership(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "lease.json"
        self.api = Api()
        self.events = []
        self.lease = Lease(
            self.api, self.file, lambda e, **x: self.events.append((e, x))
        )
        self.enterContext(patch("colab_lease.time.sleep"))

    def test_normal_and_retry_delete(self):
        self.api.fail_delete = True
        self.lease.acquire(lambda: False)
        self.assertNotIn("PRIVATE", self.file.read_text())
        self.lease.close()
        self.assertEqual(len(self.api.calls), 1)
        self.assertEqual(self.api.deletes, [self.api.calls[0]["name"]] * 2)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.events[-1][1]["delta_cu"], 0.1)
        self.assertNotIn("PRIVATE", str(self.events))

    def test_refuse_if_not_idle(self):
        self.api.rows["mine"] = {}
        with self.assertRaisesRegex(Deferred, "ACCOUNT_IN_USE"):
            self.lease.acquire(lambda: False)
        self.lease.close()
        self.assertEqual(self.api.calls + self.api.deletes, [])

    def test_lost_create_response(self):
        def late(s):
            self.api.calls.append(s)
            self.api.poll("operations/1")
            raise Deferred("TIMEOUT")

        self.api.create = late
        self.lease.acquire(lambda: False)
        self.lease.close()
        self.assertEqual(len(self.api.calls), 1)
        self.assertEqual(len(self.api.deletes), 1)

    def test_unresolved_never_blindly_creates_or_deletes(self):
        self.api.create = Mock(side_effect=Deferred("UNAVAILABLE"))
        with self.assertRaisesRegex(Deferred, "ASSIGNMENT_TIMEOUT"):
            self.lease.acquire(lambda: False, 0)
        self.api.rows["other"] = {}
        with self.assertRaisesRegex(Deferred, "CLEANUP_PENDING"):
            self.lease.close(timeout=0)
        with self.assertRaisesRegex(Deferred, "CLEANUP_PENDING"):
            self.lease.acquire(lambda: False)
        self.api.create.assert_called_once()
        self.assertFalse(self.api.deletes)
        self.assertTrue(self.file.exists())

    def test_cancel_while_waiting_then_crash_recover(self):
        with self.assertRaisesRegex(Deferred, "CANCELLED"):
            self.lease.acquire(lambda: bool(self.api.calls))
        new = Lease(self.api, self.file, Mock())
        self.assertTrue(new.restore())
        new.close()
        self.assertFalse(new.restore())
        self.assertEqual(len(self.api.calls), 1)
        self.assertEqual(len(self.api.deletes), 1)

    def test_no_card_and_conflict(self):
        for code, reason in [(8, "RESOURCE_EXHAUSTED"), (6, "CREATE_CONFLICT")]:
            self.api.poll = Mock(return_value={"done": True, "error": {"code": code}})
            with self.assertRaisesRegex(Deferred, reason):
                self.lease.acquire(lambda: False)
            self.lease.close()
        self.assertFalse(self.api.deletes)

    def test_capacity_retry_reconciles_and_uses_a_fresh_id(self):
        stop = Mock()
        stop.is_set.return_value = stop.wait.return_value = False
        empty = {
            "done": True,
            "error": {"code": 9, "details": [{"reason": "NO_RUNTIMES"}]},
        }

        def allocation(op):
            if len(self.api.calls) == 1:
                return empty
            name = self.api.calls[-1]["name"]
            self.api.rows[name] = {
                "name": name,
                "runtimeSpec": self.api.spec(),
                "connectionInfo": {},
            }
            return {"done": True, "response": self.api.rows[name]}

        self.api.poll = allocation
        self.lease.reserve(stop)
        self.lease.close()
        stop.wait.assert_called_once_with(30)
        first, second = self.api.calls
        self.assertNotEqual(first["request"], second["request"])
        self.assertEqual(self.api.deletes, [second["name"]])
        self.assertEqual(
            [k for k, _ in self.events],
            [
                "baseline",
                "requesting",
                "no_allocation",
                "waiting",
                "baseline",
                "requesting",
                "allocated",
                "releasing",
                "released",
            ],
        )

    def test_capacity_wait_can_be_cancelled(self):
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.return_value = True
        self.api.poll = Mock(
            return_value={
                "done": True,
                "error": {"code": 9, "details": [{"reason": "NO_RUNTIMES"}]},
            }
        )
        with self.assertRaisesRegex(Deferred, "CANCELLED"):
            self.lease.reserve(stop)
        self.assertFalse(self.file.exists())
        self.assertEqual(len(self.api.calls), 1)

    def test_quota_is_not_a_capacity_retry(self):
        self.api.poll = Mock(return_value={"done": True, "error": {"code": 8}})
        with self.assertRaisesRegex(Deferred, "RESOURCE_EXHAUSTED"):
            self.lease.reserve(threading.Event())
        self.lease.close()
        self.assertEqual(len(self.api.calls), 1)

    def test_capacity_retries_are_bounded(self):
        stop = Mock()
        stop.is_set.return_value = stop.wait.return_value = False
        self.api.poll = Mock(
            return_value={
                "done": True,
                "error": {"code": 9, "details": [{"reason": "NO_RUNTIMES"}]},
            }
        )
        with self.assertRaisesRegex(Deferred, "NO_RUNTIMES"):
            self.lease.reserve(stop)
        self.lease.close()
        self.assertEqual(len(self.api.calls), 3)
        self.assertEqual([call.args[0] for call in stop.wait.call_args_list], [30, 60])
        self.assertFalse(self.api.deletes)

    def test_api_returns_t4(self):
        self.api.card = "T4"
        with self.assertRaisesRegex(Deferred, "WRONG_CARD"):
            self.lease.acquire(lambda: False)
        self.lease.close()
        self.assertFalse(self.api.rows)

    def test_read_timeout_during_speech_rechecks_only_the_lease(self):
        self.lease.acquire(lambda: False)
        row = self.api.rows[self.lease.state["name"]]
        self.api.lookup = Mock(side_effect=[Deferred("TIMEOUT"), row])
        stop = Mock()
        stop.wait.return_value = False
        send = Mock()
        verify_card(self.lease, stop, send)
        stop.wait.assert_called_once_with(2)
        send.assert_called_once_with("rechecking", reason="TIMEOUT")
        self.assertEqual(len(self.api.calls), 1)
        self.assertFalse(self.api.deletes)

    def test_missing_card_is_a_terminal_failure(self):
        self.lease.acquire(lambda: False)
        self.api.rows.clear()
        stop = Mock()
        with self.assertRaisesRegex(Deferred, "L4_LOST"):
            verify_card(self.lease, stop, Mock())
        stop.wait.assert_not_called()

    def test_stale_operation_get_timeout(self):
        responses = iter((Deferred("UNAVAILABLE"), None))

        def poll(op):
            if e := next(responses):
                raise e
            return Api.poll(self.api, op)

        self.api.poll = poll
        self.lease.acquire(lambda: False)
        self.lease.close()
        self.assertEqual(len(self.api.calls), 1)

    def test_foreign_lease_not_restored(self):
        self.lease.acquire(lambda: False)
        data = json.loads(self.file.read_text())
        data["name"] = "runtimes/unrelated"
        self.file.write_text(json.dumps(data))
        with self.assertRaisesRegex(Deferred, "CHECK_PENDING_LEASE"):
            Lease(self.api, self.file).restore()
        self.assertEqual([], self.api.deletes)

    def test_unknown_project_is_actionable_without_exposing_google_error(self):
        api = Google.__new__(Google)
        api.url, api.project = "https://test.invalid/", "test-stage"
        api.session = Mock()
        response = api.session.request.return_value
        response.status_code = 400
        response.json.return_value = {
            "error": {"details": [{"reason": "USER_PROJECT_DENIED"}]}
        }
        error = RuntimeError("private response")
        error.response = response
        response.raise_for_status.side_effect = error
        with self.assertRaisesRegex(Deferred, "^USER_PROJECT_DENIED$"):
            api.spec()
        api.session.request.assert_called_once()
        self.assertEqual(api.session.request.call_args.args[0], "GET")

    def test_request_id_and_runtime_id(self):
        api = Google.__new__(Google)
        api.request = Mock()
        api.create(
            {"name": "runtimes/demo", "request": "test", "spec": {"accelerator": "L4"}}
        )
        self.assertEqual(
            api.request.call_args.kwargs["params"],
            {"requestId": "test", "runtimeId": "demo"},
        )
        with self.assertRaises(Deferred):
            api.poll("operations/../other")

    def test_no_ineligible_card(self):
        api = Google.__new__(Google)
        api.request = Mock(
            return_value={
                "runtimeSpecs": [
                    {"eligible": False, "key": {"accelerator": "L4"}},
                    {"eligible": True, "key": {"accelerator": "T4"}},
                ]
            }
        )
        with self.assertRaisesRegex(Deferred, "L4_NOT_ELIGIBLE"):
            api.spec()


class PipeTests(unittest.TestCase):
    def test_channel(self):
        connection = Notebook.__new__(Notebook)
        connection.runtime = Mock()

        def execute(code, observe, timeout):
            for part in [
                'XS_L4 {"event":"au',
                'dio","offset":0,"chunk":"AA=="}\nXS_L4 {"event":"done"}\n',
            ]:
                observe(
                    {
                        "header": {"msg_type": "stream"},
                        "content": {"name": "stdout", "text": part},
                    }
                )
            return {"content": {"status": "ok"}}

        connection.runtime._execute_streaming = execute
        callback = Mock()
        connection.speak({"text": "x'\nhello"}, callback)
        callback.assert_called_once_with(
            {"event": "audio", "offset": 0, "chunk": "AA=="}
        )

    def test_no_ready_when_silent(self):
        send = Mock()

        def silent(task, receive):
            receive({"offset": 0, "chunk": base64.b64encode(bytes(8000))})
            return {"samples": 4000}

        with patch("colab_control.Notebook") as n:
            n.return_value.speak = silent
            with self.assertRaisesRegex(Deferred, "PROBE_SILENT"):
                run_notebook({}, None, 300, queue.Queue(), threading.Event(), send)
            n.return_value.stop.assert_called_once()
            send.assert_not_called()

    def test_overlapping_turns_never_compete_for_packets(self):
        backend = ColabVoice(["mock"], 90, None, lambda: False)
        first_started, allow_reply = threading.Event(), threading.Event()
        second_started, second_read = threading.Event(), threading.Event()

        def exchange(task, receive):
            if task == 1:
                first_started.set()
                self.assertTrue(allow_reply.wait(3))
            else:
                second_read.set()
            receive(task)
            return task

        def submit():
            second_started.set()
            return backend.request(2, results.append)

        results = []
        backend._exchange = exchange
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(backend.request, 1, results.append)
            try:
                self.assertTrue(first_started.wait(2))
                second = pool.submit(submit)
                self.assertTrue(second_started.wait(2))
                self.assertFalse(second_read.wait(0.1))
            finally:
                allow_reply.set()
            self.assertEqual((first.result(), second.result()), (1, 2))
        self.assertEqual(results, [1, 2])

    def test_real_stdin_and_no_cloud_voice_fallback(self):
        source = """
import json,sys,base64
def msg(event,**kw):
 print(json.dumps(dict(event=event,**kw)),flush=True)
msg("requesting")
msg("ready",samples=4000)
for line in sys.stdin:
 assert json.loads(line)['op']=='voice'
 msg('rechecking',reason='TIMEOUT')
 msg('audio',offset=0,chunk=base64.b64encode(b'12'*4000).decode())
 msg('done',samples=4000,dt=.1,first_pcm=.06)
msg("released",instances=0,rate_cu_hour=0)
"""
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "op.jsonl"
            backend = ColabVoice([sys.executable, "-c", source], 90, log, lambda: False)
            host = SimpleNamespace(show_id="live", info={}, request=Mock())
            try:
                backend.start()
                self.assertTrue(backend.available())
                link = ColabLink(host, backend)
                chunks = []
                self.assertEqual(
                    link.request(op="voice", text="私有", on_chunk=chunks.append)[
                        "samples"
                    ],
                    4000,
                )
                self.assertEqual(chunks, [b"12" * 4000])
                self.assertIn("pcm", link.request(op="voice", text="私有"))
                host.request.assert_not_called()
                link.request(op="think")
                host.request.assert_called_once_with(op="think")
            finally:
                backend.close()
            self.assertTrue(backend.released)
            self.assertNotIn("audio", log.read_text())
            self.assertNotIn("私有", log.read_text())
