"""Runs *only* inside the allocated Colab notebook. No listening sockets."""

import base64
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path("/content/xs-l4")


def report(event, **data):
    print("XS_L4 " + json.dumps(dict(event=event, **data)), flush=True)


def boot(lifetime):
    ROOT.mkdir(mode=0o700)
    # If the workstation disappears, Google can still release its own runtime.
    watchdog = f"""
import time
from google.colab import runtime
time.sleep({int(lifetime)})
for attempt in range(10):
    try:
        runtime.unassign()
    except BaseException:
        time.sleep(5)
    else:
        break
"""
    subprocess.Popen(
        [sys.executable, "-c", watchdog],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    card = subprocess.check_output(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total",
            "--format=csv,noheader,nounits",
        ],
        text=True,
        timeout=12,
    ).strip()
    name, memory = card.split(",")
    if name.strip() != "NVIDIA L4" or int(memory) < 21300:
        raise ValueError("Unexpected hardware")
    report("hardware", gpu="L4", memory_mib=int(memory))


def load_worker(digest):
    global worker
    bundle = Path("/content/xs-l4.zip")
    if hashlib.sha256(bundle.read_bytes()).hexdigest() != digest:
        raise ValueError("Upload incomplete")
    with zipfile.ZipFile(bundle) as z:
        z.extractall(ROOT)
    bundle.unlink()
    with (ROOT / "install-output").open("w") as log:
        subprocess.run(
            ["bash", "colab_setup.sh"],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=390,
            check=True,
        )
    report("model_downloaded")
    worker = subprocess.Popen(
        ["env/bin/python", "-u", "colab_synth.py"],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=(ROOT / "synth-output").open("w"),
    )
    forward()


def forward(request=None):
    if request is not None:
        worker.stdin.write(base64.b64decode(request, validate=True) + b"\n")
        worker.stdin.flush()
    for line in worker.stdout:
        if line.startswith(b"XS_L4 "):
            print(line.decode("ascii").strip(), flush=True)
            if json.loads(line[6:])["event"] in {"warm", "done"}:
                return
    raise RuntimeError("Voice process stopped")
