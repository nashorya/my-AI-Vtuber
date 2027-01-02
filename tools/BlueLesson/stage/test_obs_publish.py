"""Local-only OBS RPC integration. The endpoint is opaque test data, never opened."""

import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit


def digest(value):
    return base64.b64encode(hashlib.sha256(value.encode()).digest()).decode()


RPC = """GetStreamServiceSettings SetStreamServiceSettings StartStream StopStream
GetVersion GetStreamStatus GetRecordStatus GetProfileList GetSceneCollectionList
CreateScene CreateSceneItem SetCurrentProgramScene GetSceneList GetInputList
GetSceneItemList GetVideoSettings CreateInput GetSpecialInputs GetInputMute
SetInputMute GetInputVolume GetInputSettings SetSceneItemIndex StartRecord
StopRecord SetSceneItemEnabled GetMediaInputStatus RemoveInput""".split()


class FakeObs:
    def __init__(self, folder):
        self.password = secrets.token_hex(32)
        self.endpoint = ("rtmps://example.bilibili.com/live", secrets.token_hex(16))
        self.original = {
            "streamServiceType": "rtmp_common",
            "streamServiceSettings": {"service": "fixture", "key": "original"},
        }
        self.service = self.original
        self.path = Path(folder).resolve() / "dummy.mkv"
        self.active = self.recording = self.muted = self.reject = False
        self.source = self.error = self.consumer = None
        self.calls = []
        self.settings = []
        self.received = 0
        self.fail_start = None

    def consume(self, address):
        # Only the loopback ffmpeg pipe created by the child. Never use RTMP settings.
        url = urlsplit(address)
        if url.scheme != "tcp" or url.hostname != "127.0.0.1" or not url.port:
            raise AssertionError("unexpected input")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream:
            stream.settimeout(10)
            stream.connect(("127.0.0.1", url.port))
            try:
                while chunk := stream.recv(65536):
                    self.received += len(chunk)
            except ConnectionResetError:
                pass

    def serve(self, ws):
        from websockets.exceptions import ConnectionClosed

        try:
            salt, prompt = secrets.token_hex(12), secrets.token_hex(12)
            auth = dict(salt=salt, challenge=prompt)
            ws.send(json.dumps(dict(op=0, d=dict(rpcVersion=1, authentication=auth))))
            hello = json.loads(ws.recv(timeout=5))
            expected = digest(digest(self.password + salt) + prompt)
            if hello["op"] != 1 or hello["d"]["authentication"] != expected:
                raise AssertionError("unexpected OBS credentials")
            ws.send(json.dumps(dict(op=2, d=dict(negotiatedRpcVersion=1))))
            for raw in ws:
                req = json.loads(raw)["d"]
                kind = req["requestType"]
                self.calls.append(kind)
                ok = not (self.reject and kind == "StartStream")
                result = self.respond(kind, req["requestData"]) if ok else {}
                response = dict(
                    requestId=req["requestId"],
                    requestType=kind,
                    requestStatus=dict(result=ok, code=100 if ok else 500),
                    responseData=result,
                )
                ws.send(json.dumps(dict(op=7, d=response)))
                if kind == "StartStream" and ok and self.fail_start:
                    self.fail_start()
                    self.active = False
                    event = {
                        "eventType": "StreamStateChanged",
                        "eventData": {
                            "outputState": "OBS_WEBSOCKET_OUTPUT_STOPPED",
                            "outputActive": False,
                        },
                    }
                    ws.send(json.dumps({"op": 5, "d": event}))
        except ConnectionClosed:
            pass
        except Exception as error:
            self.error = error

    def respond(self, kind, args):
        tick = len(self.calls)
        items = (
            []
            if not self.source
            else [dict(sourceName=self.source, sceneItemEnabled=True, sceneItemId=1)]
        )
        reads = {
            "GetVersion": dict(obsVersion="fixture", availableRequests=RPC),
            "GetProfileList": dict(currentProfileName="Show"),
            "GetSceneCollectionList": dict(currentSceneCollectionName="Rehearsal"),
            "GetSpecialInputs": {},
            "GetSceneList": dict(
                currentProgramSceneName="Xiaoshuang",
                scenes=[dict(sceneName="Xiaoshuang")],
            ),
            "GetSceneItemList": dict(sceneItems=items),
            "GetInputList": dict(inputs=[dict(inputName=self.source)] if items else []),
            "GetVideoSettings": dict(baseWidth=1280, baseHeight=720),
            "GetInputMute": dict(inputMuted=self.muted),
            "GetInputVolume": dict(inputVolumeMul=1),
            "GetMediaInputStatus": dict(mediaState="OBS_MEDIA_STATE_PLAYING"),
            "GetStreamServiceSettings": self.service,
            "GetStreamStatus": dict(
                outputActive=self.active,
                outputReconnecting=False,
                outputTotalFrames=tick,
                outputBytes=tick * 1024,
            ),
            "GetRecordStatus": dict(
                outputActive=self.recording,
                outputPaused=False,
                outputDuration=tick * 100,
                outputBytes=tick * 1024,
            ),
        }
        if kind in reads:
            return reads[kind]
        if kind == "CreateInput":
            self.source = args["inputName"]
            self.consumer = threading.Thread(
                target=self.consume, daemon=True, args=(args["inputSettings"]["input"],)
            )
            self.consumer.start()
            return dict(sceneItemId=1, inputUuid="fake-source")
        if kind == "RemoveInput":
            self.source = None
        elif kind == "SetInputMute":
            self.muted = args["inputMuted"]
        elif kind == "StartRecord":
            self.recording = True
        elif kind == "StopRecord":
            self.recording = False
            self.path.write_bytes(bytes(8192))
            return dict(outputPath=str(self.path))
        elif kind == "SetStreamServiceSettings":
            self.settings.append(args)
            self.service = args
        elif kind in ("StartStream", "StopStream"):
            self.active = kind == "StartStream"
        else:
            raise AssertionError("unexpected command: " + kind)
        return {}


@unittest.skipUnless(os.getenv("BLUE_RELAY_EXE"), "requires the local C# relay")
class PublishTests(unittest.TestCase):
    def setUp(self):
        from websockets.sync.server import serve
        from obs_pipe import ObsInput

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = FakeObs(folder.name)
        self.server = serve(self.fake.serve, "127.0.0.1", 0)
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(self.server.shutdown)
        host, port = self.server.socket.getsockname()
        self.assertEqual(host, "127.0.0.1")
        self.assertTrue(port > 0)
        allowed = (
            "PATH",
            "SYSTEMROOT",
            "SystemRoot",
            "DOTNET_ROOT",
            "LD_LIBRARY_PATH",
            "TEMP",
            "TMP",
            "TMPDIR",
        )
        env = {k: os.environ[k] for k in allowed if k in os.environ}
        env.update(
            HER_OBS_PORT=str(port),
            HER_OBS_PASSWORD=self.fake.password,
            NO_PROXY="127.0.0.1",
            no_proxy="127.0.0.1",
        )
        self.obs = ObsInput(os.environ["BLUE_RELAY_EXE"], endpoint=self.fake.endpoint)
        sandbox = patch.dict(os.environ, env, clear=True)
        sandbox.start()
        self.addCleanup(sandbox.stop)

    def tearDown(self):
        if self.fake.consumer:
            self.fake.consumer.join(2)
            self.assertFalse(self.fake.consumer.is_alive())
        if self.fake.error:
            raise self.fake.error

    def test_start_stop_restore(self):
        from record import BLOCK

        with self.obs as obs:
            self.assertTrue(obs.streaming)
            self.assertTrue(self.fake.active)
            settings = self.fake.service["streamServiceSettings"]
            self.assertEqual((settings["server"], settings["key"]), self.fake.endpoint)
            obs.write(bytes(1600 * 900 * 3), bytes(BLOCK * 2))
        self.assertTrue(obs.stopped)
        self.assertFalse(self.fake.active or self.fake.recording)
        self.assertGreater(self.fake.received, 65536)
        self.assertEqual(self.fake.service, self.fake.original)
        self.assertEqual(len(self.fake.settings), 2)
        self.assertEqual(
            [k for k in self.fake.calls if k.startswith(("Start", "Stop"))],
            ["StartRecord", "StartStream", "StopStream", "StopRecord"],
        )

    def check_early_stop(self, new_failure):
        from obs_pipe import ObsInput, StreamStartError

        base = self.fake.path.parent
        os.environ["APPDATA"] = str(base)
        log = base / "obs-studio" / "logs" / "2026-12-28 02-29-36.txt"
        log.parent.mkdir(parents=True)
        log.write_text("04:18:33.810 RTMP_Connect failed to connect 11001\n")

        def stop():
            with log.open("a") as f:
                if new_failure:
                    f.write(
                        "05:11:59.701 RTMP_Connect failed to connect not-a-secret 11001\n"
                    )
                f.write("05:11:59.707 Streaming Stop\n")

        self.fake.fail_start = stop
        obs = ObsInput(self.obs.exe, endpoint=self.fake.endpoint, audio_master=True)
        with self.assertRaises(StreamStartError) as error, obs:
            self.fail("attempted to start the audio clock after OBS stopped")
        self.assertEqual("11001" in str(error.exception), new_failure)
        self.assertNotIn("not-a-secret", str(error.exception))
        self.assertFalse(obs.ready or obs.streaming or obs.clock.negotiated)
        self.assertEqual(obs.received, 0)
        self.assertEqual(self.fake.calls.count("StartStream"), 1)
        self.assertNotIn("StopStream", self.fake.calls)
        self.assertFalse(self.fake.active or self.fake.recording)
        self.assertEqual(self.fake.service, self.fake.original)

    def test_051106_rtmp_11001(self):
        self.check_early_stop(True)

    def test_no_stale_11001(self):
        self.check_early_stop(False)

    def test_refused_start_only_restores_settings(self):
        self.fake.reject = True
        with self.assertRaises(RuntimeError), self.obs:
            self.fail("unconfirmed start")
        self.assertEqual(self.fake.calls.count("StartStream"), 1)
        self.assertNotIn("StopStream", self.fake.calls)
        self.assertEqual(self.fake.service, self.fake.original)
        self.assertFalse(self.fake.recording)

    def test_cancel_before_publish(self):
        self.obs.cancelled = lambda: "StartRecord" in self.fake.calls
        with self.assertRaises(InterruptedError), self.obs:
            self.fail("cancelled during warmup")
        self.assertNotIn("StartStream", self.fake.calls)
        self.assertNotIn("StopStream", self.fake.calls)
        self.assertFalse(self.fake.active)

    def test_existing_stream_left_untouched(self):
        self.fake.active = True
        with self.assertRaises(RuntimeError), self.obs:
            self.fail("existing stream accepted")
        self.assertTrue(self.fake.active)
        self.assertFalse(self.fake.settings)
        self.assertNotIn("StopStream", self.fake.calls)
        self.assertNotIn("StartStream", self.fake.calls)

    def test_takeover_never_stops_or_overwrites_operator(self):
        with self.assertRaises(RuntimeError), self.obs:
            self.fake.service = {
                "streamServiceType": "rtmp_common",
                "streamServiceSettings": {"service": "operator"},
            }
        self.assertTrue(self.fake.active)
        self.assertNotIn("StopStream", self.fake.calls)
        self.assertEqual(self.fake.calls.count("StartStream"), 1)
        self.assertEqual(len(self.fake.settings), 1)
        self.assertEqual(
            self.fake.service["streamServiceSettings"]["service"], "operator"
        )
