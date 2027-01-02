"""One Linux/macOS controller per private studio pipe. Never start a broadcast."""

import argparse
import base64
import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from colab_kernel import Notebook
from colab_lease import Deferred, Google, Lease, note, reason
from colab_preflight import configured_project
from tts_l4 import read_bank


def run_notebook(info, recipe, lifetime, inbox, stop, send):
    notebook = Notebook(info, send)
    try:
        notebook.start(recipe, lifetime)
        # A warmed pool alone is not admission. Require a fresh, non-silent
        # utterance over the same stream used for programme speech.
        count = peak = 0

        def check(part):
            import array

            nonlocal count, peak
            data = base64.b64decode(part["chunk"], validate=True)
            if part["offset"] != count or not data or len(data) % 2:
                raise Deferred("PROBE_INVALID")
            count += len(data) // 2
            peak = max(peak, max(map(abs, array.array("h", data))))

        result = notebook.speak({"text": "天边刚刚有颗流星划过去了。"}, check)
        if count != result["samples"] or not 3000 < count <= 720000 or peak <= 131:
            raise Deferred("PROBE_SILENT")
        send("ready", samples=count, first_pcm=result["first_pcm"])
        while not stop.is_set():
            task = inbox.get()
            if task is None:
                return

            def audio(part):
                send("audio", offset=part["offset"], chunk=part["chunk"])

            answer = notebook.speak(task, audio)
            send(
                "done",
                samples=answer["samples"],
                dt=answer["dt"],
                first_pcm=answer["first_pcm"],
            )
    finally:
        notebook.stop()


def verify_card(lease, stop, send):
    # A temporary failure of a read-only Google check does not prove the
    # voice worker is down. Never repeat creation or a speech request here.
    for delay in (2, 5, None):
        try:
            row = lease.api.lookup(lease.state["name"])
        except Deferred as exc:
            if delay is None or reason(exc) not in {
                "UNAVAILABLE",
                "TIMEOUT",
                "READ_FAILED",
                "RATE_LIMITED",
            }:
                raise
            send("rechecking", reason=reason(exc))
            if stop.wait(delay):
                return
        else:
            if not row or row.get("runtimeSpec", {}).get("accelerator") != "L4":
                raise Deferred("L4_LOST")
            return


def supervise(lease, info, recipe, seconds, inbox, stop, send):
    finished = threading.Event()
    error = []

    def worker():
        try:
            run_notebook(info, recipe, seconds + 600, inbox, stop, send)
        except BaseException as exc:  # noqa: BLE001 - propagate worker failure to owner
            error.append(exc)
        finally:
            finished.set()

    threading.Thread(target=worker, daemon=True).start()
    next_probe = time.monotonic() + 30
    deadline = time.monotonic() + seconds + 550
    while not finished.wait(0.25):
        if stop.is_set():
            return
        if time.monotonic() >= deadline:
            raise Deferred("LEASE_EXPIRED")
        if time.monotonic() >= next_probe:
            verify_card(lease, stop, send)
            next_probe = time.monotonic() + 30
    if error:
        raise error[0]


def read_pipe(inbox, stop):
    try:
        for raw in iter(os.fdopen(os.dup(0), "rb").readline, b""):
            if len(raw) > 16384:
                return
            task = json.loads(raw)
            if task.get("op") != "voice":
                return
            inbox.put_nowait(
                {
                    k: task[k]
                    for k in ("text", "emotion", "intensity", "previous", "voice_arc")
                    if k in task
                }
            )
    except (ValueError, AttributeError, queue.Full):
        pass
    finally:
        stop.set()
        try:
            inbox.put_nowait(None)
        except queue.Full:
            pass


def main():
    from filelock import FileLock, Timeout

    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("check", "serve", "probe", "recover", "guard"))
    parser.add_argument("--seconds", type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600:
        raise Deferred("INVALID_DURATION")
    store = Path.home() / ".local" / "state" / "xs-colab"
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = FileLock(str(store / "owner.lock"))
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.set())

    def emit(event, **data):
        try:
            if args.mode == "guard":
                with (store / "recovery.jsonl").open("a", encoding="utf8") as log:
                    log.write(
                        json.dumps(dict(at=time.time(), event=event, **data)) + "\n"
                    )
            else:
                note(event, **data)
        except BrokenPipeError:
            stop.set()

    try:
        lock.acquire(timeout=-1 if args.mode == "guard" else 0)
    except Timeout:
        raise Deferred("CONTROLLER_BUSY") from None
    try:
        journal = store / "lease.json"
        if args.mode in ("guard", "recover") and not journal.exists():
            emit("no_pending_lease")
            return
        api = Google(configured_project())
        lease = Lease(api, journal, emit)
        if args.mode == "check":
            emit("check", pending=journal.exists(), spec=api.spec(), **api.inventory())
            return
        if lease.restore():
            lease.close(timeout=600 if args.mode == "guard" else 150)
            if args.mode in ("serve", "probe"):
                raise Deferred("RECOVERED_PREVIOUS_SHOW")
            return
        if args.mode not in ("serve", "probe"):
            return
        recipe = Path(os.environ["BLUE_COLAB_REFS"])
        read_bank(recipe)
        inbox = queue.Queue(2)
        if args.mode == "probe":
            # Warm the three voices, measure a fresh utterance, then close.
            inbox.put_nowait(None)
            args.seconds = 60
        else:
            threading.Thread(target=read_pipe, args=(inbox, stop), daemon=True).start()
        # If the controller itself is killed, the independent process takes
        # the lock and reconciles the journal with the very same account.
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "guard"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            info = lease.reserve(stop)
            if not stop.is_set():
                supervise(lease, info, recipe, args.seconds, inbox, stop, emit)
        except Exception as exc:
            emit("deferred", reason=reason(exc))
            raise
        finally:
            stop.set()
            lease.close()
    finally:
        lock.release()


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - redact all client exceptions
        note("failed", reason=reason(exc))
        sys.exit(2)
