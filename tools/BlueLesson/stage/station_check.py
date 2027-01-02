"""Run the release station against a disposable loopback desk, with no platform, TTS or model."""

import argparse
from contextlib import asynccontextmanager, contextmanager
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import httpx
import uvicorn
from fastapi import FastAPI


@contextmanager
def desk():
    # Use the released router and lease implementation, without loading a production app.
    sys.path.insert(0, str(Path.cwd()))
    from her.live_station import Desk, router

    @asynccontextmanager
    async def lifespan(app):
        app.state.live_stage = SimpleNamespace(station=Desk(), busy=False)
        try:
            yield
        finally:
            app.state.live_stage.station.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(router)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(
            app, access_log=False, log_level="warning", proxy_headers=False
        )
        service = uvicorn.Server(config)
        thread = threading.Thread(
            target=service.run, kwargs=dict(sockets=[sock]), daemon=True
        )
        thread.start()
        try:
            until = time.monotonic() + 8
            while not service.started:
                if not thread.is_alive() or time.monotonic() > until:
                    raise RuntimeError("Local desk startup failed")
                time.sleep(0.05)
            yield port
        finally:
            service.should_exit = True
            thread.join(5)


def make_copy(out):
    # Do not consume or remove any pending result from the operator's own workstation.
    out.mkdir(mode=0o700, exist_ok=False)
    for folder in ("Ready", "renderer", "demo", "her"):
        shutil.copytree(
            folder, out / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )
    for filename in ("attention.json", "params.json", "room.png"):
        shutil.copy2(filename, out / filename)


def check(client, child, out, full):
    route = "/ops/live-stage/station"
    job = secrets.token_hex(16)
    data = dict(job=job, profile="demo", ttl=35)
    started = time.monotonic()
    client.post(route, json=data).raise_for_status()
    state, running, cancelling = None, None, False
    while time.monotonic() - started < 210:
        if child.poll() is not None:
            raise RuntimeError("Workstation exited before the result arrived")
        status = client.get(route, params=dict(job=job))
        status.raise_for_status()
        row = status.json()
        if state != row["phase"]:
            state = row["phase"]
            print("Desk", state, flush=True)
        if state == "running":
            if running is None:
                running = time.monotonic()
                res = client.post(route, json=data)
                res.raise_for_status()
                if res.json()["phase"] != "running":
                    raise RuntimeError("Repeated submission changed the running job")
                if (
                    client.post(
                        route, json=dict(data, job=secrets.token_hex(16))
                    ).status_code
                    != 409
                ):
                    raise RuntimeError("Desk accepted a concurrent rehearsal")
            if not full and not cancelling and time.monotonic() - running > 5:
                client.post(route + "/cancel", json=dict(job=job)).raise_for_status()
                cancelling = True
        elif state == ("done" if full else "cancelled"):
            home = out / ".station"
            if not (home / "pending.json").exists() and row["device_state"] == "idle":
                clip = home / job / "take" / "full.mp4"
                result = row["result"]
                if not (running and clip.is_file() and clip.stat().st_size > 4096):
                    raise RuntimeError(
                        "No completed local media. Check the renderer and FFmpeg."
                    )
                if full and (
                    result["calls"] or result["frames"] != 1913 or result["public_live"]
                ):
                    raise RuntimeError("Unexpected full rehearsal receipt")
                print("PASS", state, clip)
                return
        elif state not in ("queued", "offered", "cancelling"):
            raise RuntimeError(f"Unexpected rehearsal status {state}")
        time.sleep(0.2)
    raise TimeoutError("No confirmed station receipt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=Path("win-x64/Rehearsal.exe"))
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.parent != Path.cwd() or not args.exe.is_file() or not args.python.is_file():
        parser.error(
            "Choose a new output directory in the kit root and valid executable paths"
        )
    make_copy(out)
    key, ops = secrets.token_hex(32), secrets.token_hex(32)
    os.environ.update(HER_STATION_TOKEN=key, HER_STATION_OPERATOR_TOKEN=ops)
    with (
        desk() as port,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": "Bearer " + ops},
            timeout=5,
            trust_env=False,
        ) as client,
    ):
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("HER_", "BLUE_SSH", "PYTHONPATH"))
        }
        env.update(
            HER_STATION_TOKEN=key,
            HER_STAGE_PYTHON=str(args.python.absolute()),
            HER_STATION_URL=f"ws://127.0.0.1:{port}/ws/live-stage/station",
        )
        with subprocess.Popen(
            [str(args.exe.resolve()), "station"],
            cwd=out,
            env=env,
            stdin=subprocess.PIPE,
        ) as child:
            try:
                check(client, child, out, args.full)
            finally:
                if child.poll() is None:
                    child.stdin.write(b"/quit\n")
                    child.stdin.flush()
                    try:
                        child.wait(timeout=45)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        raise


if __name__ == "__main__":
    main()
