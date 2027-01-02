"""Transport for a private rehearsal stage. The helper exits on EOF."""

import base64
import json
import os
import shlex
import subprocess
import threading
from contextlib import suppress
from pathlib import Path


class StageFailure(RuntimeError):
    def __init__(self, data):
        self.quota = data.get("quota", [])
        flags = set(data.get("flags") or ())
        status = data.get("status")
        self.blocked = status in (401, 402, 403, 429) or bool(
            flags
            & {
                "service has been disabled",
                "quota",
                "exhausted",
                "login",
                "auth",
                "429",
            }
        )
        self.transient = not self.blocked and (
            status in (408, 500, 502, 503, 504)
            or bool(flags & {"timeout", "503"})
            or data.get("error")
            in ("TimeoutError", "ConnectError", "ReadTimeout", "ConnectTimeout")
        )
        super().__init__(data.get("error", "request failed"))


def _embedded_module(name):
    # The Windows kit already ships the helpers. No source installation or restart on her-main.
    import base64
    import zlib

    src = Path(__file__).with_name(name + ".py").read_bytes()
    blob = base64.b64encode(zlib.compress(src, 9))
    return (
        "import base64, zlib, types, sys\n"
        f"sys.modules['{name}'] = types.ModuleType('{name}')\n"
        f"exec(zlib.decompress(base64.b64decode({blob!r})), vars(sys.modules['{name}']))\n"
    )


def completed_show(metrics, session, air):
    """Project only playback acknowledgements. Never export the raw report."""
    lines = []
    seen = set()
    for row in metrics:
        turn = row.get("turn_id")
        if (
            not turn
            or row.get("skip_memory")
            or turn in seen
            or row.get("outcome") != "played"
            or row.get("first_sound") is None
            or row.get("end") is None
            or row["end"] <= row["first_sound"]
        ):
            continue
        seen.add(turn)
        if row.get("scene") in ("portrait", "reverse") or row.get("link_phase"):
            continue
        text = row.get("public_line")
        if isinstance(text, str) and text.strip() and len(text) <= 70:
            line = {"turn": turn, "text": text, "scene": row["scene"]}
            if row.get("reply_topic") and row.get("origin") == "audience":
                line["topic"] = row["reply_topic"]
            lines.append(line)
    return dict(session=session, air=air, lines=lines)


def archive_show(session, metrics, *, air, timeline=()):
    packet = completed_show(metrics, session, air)
    # Only adjacent reveal + pen stop count. Never use the planned stroke
    # count or include the winner's name, UID, chat, images or unpublished hints.
    packet["draws"] = [
        dict(
            answer=result.get("answer"),
            strokes=stop.get("completed"),
            won=result["event"] == "won",
        )
        for result, stop in zip(timeline, timeline[1:])
        if result.get("scene") == stop.get("scene") == "draw"
        and result.get("event") in ("won", "time_up")
        and stop.get("event") == "pen_stopped"
    ]
    if not packet["lines"]:
        return {"saved": False, "count": 0}
    code = _embedded_module("stage_memory") + (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from her.config import load_settings\n"
        "from stage_memory import remember_show\n"
        "settings=load_settings(Path('/etc/her/her.toml'))\n"
        "print(json.dumps(remember_show(settings, json.load(sys.stdin))))"
    )
    cmd = [
        "systemd-run",
        "--quiet",
        "--pipe",
        "--wait",
        "--collect",
        "--uid=her",
        "--working-directory=/opt/her",
        "--property=NoNewPrivileges=yes",
        "--property=RuntimeMaxSec=25s",
        "/opt/her/.venv/bin/python",
        "-c",
        code,
    ]
    proc = subprocess.run(
        [*shlex.split(os.environ["BLUE_SSH"]), shlex.join(cmd)],
        input=json.dumps(packet).encode(),
        capture_output=True,
        timeout=35,
    )
    if proc.returncode:
        raise RuntimeError("archive failed")
    return json.loads(proc.stdout.splitlines()[-1])


class StageLink:
    def __init__(self):
        runner = Path(__file__).with_name("voice_host.py").read_text(encoding="utf-8")
        # Send the same dependency-free codec with the existing private SSH worker.
        codec = Path(__file__).with_name("speech_wire.py").read_text(encoding="utf-8")
        runner = runner.replace("from speech_wire import pack_voice", codec, 1)
        # Keep the SSH command comfortably below the Windows CreateProcess limit.
        # This switch affects only the private worker, never the main service.
        import zlib

        self.drama = os.getenv("BLUE_STAGE_DRAMA") == "1"
        source = base64.b64encode(zlib.compress(runner.encode(), 9))
        runner = "".join(
            _embedded_module(name)
            for name in (
                "stage_memory",
                "stage_research",
                "voice_expression",
                "moss_voice",
                "drama_voice",
            )
        )
        if os.getenv("BLUE_PUBLIC_RESEARCH") == "1":
            runner += "import os\nos.environ['XS_RESEARCH'] = '1'\n"
        if self.drama:
            runner += "import os\nos.environ['HER_STAGE_TTS'] = 'drama-3'\n"
        runner += f"exec(zlib.decompress(base64.b64decode({source!r})))\n"
        # A short remote command works on Windows even as the helper grows.
        # Require a greeting before sending source to the private subprocess.
        self.payload = base64.b64encode(zlib.compress(runner.encode(), 9)) + b"\n"
        args = [
            "systemd-run",
            "--quiet",
            "--pipe",
            "--wait",
            "--collect",
            "--uid=her",
            "--working-directory=/opt/her",
            "--property=EnvironmentFile=/etc/her/main.env",
            "--property=EnvironmentFile=-/etc/her/stage-voice.env",
            "--setenv=HER_AGY_MONITOR=1",
            "--property=RuntimeMaxSec=65m",
            "--property=NoNewPrivileges=yes",
            "/opt/her/.venv/bin/python",
            "-u",
            "-c",
            "import sys,base64,zlib;print('BLUE_PAYLOAD',flush=True);"
            "exec(zlib.decompress(base64.b64decode(sys.stdin.buffer.readline(524288),validate=False)))",
        ]
        self.command = [*shlex.split(os.environ["BLUE_SSH"]), shlex.join(args)]
        self.closed = threading.Event()
        self.serial = threading.Lock()
        self.proc = None
        self.connections = 0
        self._connect()
        self.show_id = self.info.get("session")

    def _connect(self):
        env = os.environ.copy()
        # SSH only needs its own credentials. Stage secrets are local to the server.
        for name in tuple(env):
            if name.upper().startswith(("MOSS_", "FISH_")):
                env.pop(name)
        for key in (
            "HER_OBS_PASSWORD",
            "HER_LIVE_TOKEN",
            "HER_OPENBLIVE_TOKEN",
            "BILIBILIVE_API_TOKEN",
            "HER_PK_ARMED",
            "HER_PK_UID",
        ):
            env.pop(key, None)
        self.proc = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env
        )
        try:
            self.info = self._exchange(None, 25)
            if self.info.get("model") != "gemini-helium-low":
                raise ValueError("Unexpected live model")
            if self.drama and (
                self.info.get("voice") != "drama-3"
                or self.info.get("directed") is not True
            ):
                raise ValueError("Drama 3 emotion control unavailable")
        except BaseException:
            self._discard()
            raise
        self.connections += 1

    def _exchange(self, payload, timeout, on_chunk=None):
        proc = self.proc
        expired = threading.Event()

        def interrupt():
            expired.set()
            proc.kill()

        timer = threading.Timer(timeout, interrupt)
        timer.daemon = True
        timer.start()
        try:
            if self.closed.is_set():
                raise ConnectionError("stage closed")
            if payload is not None:
                proc.stdin.write(payload)
                proc.stdin.flush()
            count = 0
            offered = False
            for line in proc.stdout:
                if payload is None and not offered and line.strip() == b"BLUE_PAYLOAD":
                    proc.stdin.write(self.payload)
                    proc.stdin.flush()
                    offered = True
                    continue
                if line.startswith(b"BLUE_STAGE "):
                    answer = json.loads(line[11:])
                    if not isinstance(answer, dict):
                        raise ValueError("invalid stage response")
                    if "error" in answer:
                        raise StageFailure(answer)
                    if "chunk" in answer:
                        if (
                            on_chunk is None
                            or answer.get("offset") != count
                            or len(answer["chunk"]) > 11000
                        ):
                            raise ValueError("unexpected audio packet")
                        pcm = base64.b64decode(answer["chunk"], validate=True)
                        count += len(pcm) // 2
                        if not pcm or len(pcm) % 2 or count > 720000:
                            raise ValueError("invalid audio packet")
                        on_chunk(pcm)
                        continue
                    if on_chunk is not None and (
                        count <= 3000 or answer.get("samples") != count
                    ):
                        raise ValueError("incomplete audio response")
                    return answer
            raise ConnectionError("stage connection closed")
        except OSError as exc:
            if expired.is_set():
                raise TimeoutError("stage helper deadline") from exc
            raise
        finally:
            timer.cancel()

    def request(self, *, on_chunk=None, **data):
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False).encode() + b"\n"
        with self.serial:
            if self.closed.is_set():
                raise ConnectionError("stage closed")
            # Only a NEW request may start another worker. Never resubmit a
            # potentially billable request after losing its acknowledgement.
            if self.proc is None or self.proc.poll() is not None:
                self._discard()
                self._connect()
            try:
                return self._exchange(
                    payload, {"think": 95, "health": 4}.get(data["op"], 50), on_chunk
                )
            except StageFailure:
                raise
            except (OSError, ValueError, TypeError, RuntimeError):
                self._discard()
                raise

    def _discard(self, graceful=False):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        if not graceful:
            proc.kill()
        with suppress(OSError):
            proc.stdin.close()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        finally:
            proc.stdout.close()

    def close(self):
        self.closed.set()
        if not self.serial.acquire(blocking=False):
            # Unblock a pipe read or a full input buffer on the worker thread.
            proc = self.proc
            if proc is not None:
                proc.kill()
            self.serial.acquire()
        try:
            self._discard(graceful=True)
        finally:
            self.serial.release()
