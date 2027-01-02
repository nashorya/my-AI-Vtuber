"""Exercise pipe shutdown and connection loss with a real local subprocess."""

import os
import shlex
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stage_link import StageFailure, StageLink

HELPER = """
import sys, json, time
from pathlib import Path
def emit(**data):
    print("BLUE_STAGE " + json.dumps(data), flush=True)
emit(model=sys.argv[1])
for line in sys.stdin:
    op = json.loads(line)["op"]
    with Path(__file__).with_suffix(".log").open("a") as out:
        print(op, file=out)
    if op == "lost":
        sys.exit()
    if op == "hang":
        time.sleep(20)
    if op == "error":
        emit(error="unavailable")
    else:
        emit(op=op)
"""


class LinkTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, "worker.py")
        self.path.write_text(HELPER)
        self.log = self.path.with_suffix(".log")

    def link(self, model="gemini-helium-low"):
        command = shlex.join([sys.executable, str(self.path), model])
        with patch.dict(os.environ, {"BLUE_SSH": command}):
            link = StageLink()
        self.addCleanup(link.close)
        return link

    def test_never_resend_after_uncertain_transport_failure(self):
        link = self.link()
        with self.assertRaises(ConnectionError):
            link.request(op="lost")
        self.assertEqual(link.request(op="voice"), {"op": "voice"})
        self.assertEqual(self.log.read_text().splitlines(), ["lost", "voice"])
        self.assertEqual(link.connections, 2)

    def test_rejected_turn_does_not_discard_worker(self):
        link = self.link()
        with self.assertRaises(StageFailure):
            link.request(op="error")
        self.assertEqual(link.request(op="think"), {"op": "think"})
        self.assertEqual(link.connections, 1)

    def test_close_unblocks_outstanding_request_and_prevents_reopen(self):
        link = self.link()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(link.request, op="hang")
            until = time.monotonic() + 3
            while not self.log.exists() and time.monotonic() < until:
                time.sleep(0.01)
            link.close()
            with self.assertRaises(ConnectionError):
                future.result(2)
            with self.assertRaises(ConnectionError):
                link.request(op="think")
        self.assertEqual(self.log.read_text().strip(), "hang")

    def test_wrong_model_fails_handshake(self):
        with self.assertRaises(ValueError):
            self.link("other")

    def test_drama_requires_handshake(self):
        with (
            patch.dict(os.environ, BLUE_STAGE_DRAMA="1"),
            self.assertRaisesRegex(ValueError, "Drama 3"),
        ):
            self.link()
