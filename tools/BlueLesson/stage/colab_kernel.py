"""Colab CLI notebook transport. Never export the login or expose a public port."""

import base64
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from colab_lease import Deferred
from tts_l4 import read_bank, warmups

HERE = Path(__file__).resolve().parent


def bundle(root, target):
    bank = read_bank(root)
    meta = {}
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for key, (raw, text) in bank.items():
            meta[key] = {"text": text, "sha": hashlib.sha256(raw).hexdigest()}
            z.writestr("refs/" + key + ".wav", raw)
        z.writestr("refs.json", json.dumps(meta))
        for name in (
            "voice_expression.py",
            "tts_l4.py",
            "drama_voice.py",
            "colab_setup.sh",
            "colab_synth.py",
            "colab_notebook.py",
        ):
            z.writestr(name, (HERE / name).read_text(encoding="utf8"))
    return hashlib.sha256(target.read_bytes()).hexdigest()


class Notebook:
    def __init__(self, info, emit):
        from colab_cli.runtime import ColabRuntime

        if urlsplit(info["url"]).scheme != "https":
            raise Deferred("INVALID_RUNTIME")
        self.proxy = SimpleNamespace(url=info["url"], token=info["token"])
        self.runtime = ColabRuntime(self.proxy.url, self.proxy.token)
        self.emit = emit

    def execute(self, code, expected, timeout, receive=None):
        # The CLI's public execute_code coalesces adjacent stdout. Consume raw
        # kernel messages to keep sample offsets stable under WebSocket batching.
        partial = ""
        final = None

        def observe(msg):
            nonlocal partial, final
            if (
                msg["header"]["msg_type"] != "stream"
                or msg["content"]["name"] != "stdout"
            ):
                return
            partial += msg["content"]["text"]
            while "\n" in partial:
                row, partial = partial.split("\n", 1)
                if not row.startswith("XS_L4 "):
                    continue
                record = json.loads(row[6:])
                if final is not None:
                    raise Deferred("UNEXPECTED_OUTPUT")
                if record["event"] == expected:
                    final = record
                elif record["event"] == "model_downloaded":
                    self.emit("model_downloaded")
                elif record["event"] == "audio" and receive:
                    receive(record)
                else:
                    raise Deferred("UNEXPECTED_OUTPUT")

        result = self.runtime._execute_streaming(code, observe, timeout)
        if result["content"].get("status") != "ok" or not final:
            raise Deferred("KERNEL_" + expected.upper() + "_FAILED")
        return final

    def start(self, recipe, lifetime):
        from colab_cli import contents

        contents.REQUEST_TIMEOUT = (12, 45)
        init = (HERE / "colab_notebook.py").read_text(encoding="utf8")
        card = self.execute(init + f"\nboot({int(lifetime)})", "hardware", 45)
        if card["gpu"] != "L4":
            raise Deferred("WRONG_CARD")
        self.emit("hardware", gpu="L4", memory_mib=card["memory_mib"])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "voice.zip"
            digest = bundle(recipe, target)
            contents.ContentsClient(self.proxy).upload(
                str(target), "/content/xs-l4.zip"
            )
        self.emit("preparing")
        result = self.execute(f"load_worker({digest!r})", "warm", 450)
        presets = result["presets"]
        if [p["emotion"] for p in presets] != [
            m for m, _ in warmups(read_bank(recipe))
        ]:
            raise Deferred("PREWARM_INCOMPLETE")
        self.emit("warm", presets=presets)

    def speak(self, task, receive):
        encoded = base64.b64encode(json.dumps(task, allow_nan=False).encode()).decode()
        return self.execute(f"forward({encoded!r})", "done", 48, receive)

    def stop(self):
        self.runtime.stop()
