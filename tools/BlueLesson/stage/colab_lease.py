"""One named Colab L4 per show. Use the public long-running API, not CLI assign."""

import json
import os
import re
import time
import uuid
from pathlib import Path

from colab_preflight import _amount, failure, reader


class Deferred(RuntimeError):
    """Only stable, non-sensitive codes may cross the stage boundary."""


def credentials():
    from colab_cli import auth
    from google.oauth2.credentials import Credentials

    path = Path(auth.LEGACY_TOKEN_PATH)
    if os.name != "nt" and path.exists():
        import stat

        st = path.lstat()
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.getuid()
            or st.st_mode & 0o077
        ):
            raise Deferred("LOGIN_PERMISSIONS")
        return Credentials.from_authorized_user_file(str(path))
    raw = auth._get_token_from_keyring()
    if not raw:
        raise Deferred("LOGIN_REQUIRED")
    return Credentials.from_authorized_user_info(json.loads(raw))


class Google:
    def __init__(self, project):
        from colab_cli.client import TUN_ENDPOINT, Client, Prod
        from google.auth.transport.requests import AuthorizedSession

        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,20}", project):
            raise Deferred("PROJECT_REQUIRED")
        self.project = project
        self.session = AuthorizedSession(credentials())
        self.read = reader(Client(Prod(), self.session), TUN_ENDPOINT)
        self.url = Prod().public_api + "/v1beta/"

    def request(self, path, method="GET", **kwargs):
        try:
            response = self.session.request(
                method,
                self.url + path,
                headers={"x-goog-user-project": self.project},
                timeout=(8, 22),
                allow_redirects=False,
                **kwargs,
            )
            if (
                response.status_code == 404
                and method == "GET"
                and path.startswith("runtimes/")
            ):
                return None
            response.raise_for_status()
            if not response.ok or response.is_redirect:
                raise Deferred("BAD_RESPONSE")
            return response.json() if response.content else {}
        except Deferred:
            raise
        except Exception as exc:  # noqa: BLE001 - do not leak Google response bodies
            status = failure(exc)
            # Google can return a bad quota project as HTTP 400. Preserve
            # the safe ErrorInfo reason so the operator knows what to fix.
            if status["reason"] in {"USER_PROJECT_DENIED", "CONSUMER_INVALID"}:
                raise Deferred(status["reason"]) from None
            if status.get("http") in (400, 409, 422):
                raise Deferred(
                    "CREATE_REJECTED" if method == "POST" else "BAD_REQUEST"
                ) from None
            raise Deferred(status["reason"]) from None

    def spec(self):
        for row in self.request("runtimespecs").get("runtimeSpecs", []):
            key = row.get("key", {})
            if (
                key.get("variant") == "VARIANT_GPU"
                and key.get("accelerator") == "L4"
                and row.get("eligible") is True
                and key.get("shape") in ("SHAPE_HIGHMEM", "SHAPE_STANDARD")
            ):
                return key
        raise Deferred("L4_NOT_ELIGIBLE")

    def inventory(self):
        rows = self.request("runtimes").get("runtimes", [])
        u = self.read("usage")
        rate = _amount(u.get("consumptionRateHourly"))
        balance = _amount(u.get("currentBalance"))
        if (
            not isinstance(rows, list)
            or u.get("assignmentsCount") != len(rows)
            or rate is None
            or rate < 0
            or balance is None
            or (not rows and rate > 0)
        ):
            raise Deferred("ACCOUNT_INCONSISTENT")
        return {"instances": len(rows), "balance_cu": balance, "rate_cu_hour": rate}

    def create(self, state):
        return self.request(
            "runtimes",
            "POST",
            params={
                "runtimeId": state["name"].split("/")[1],
                "requestId": state["request"],
            },
            json={"runtimeSpec": state["spec"]},
        )

    def poll(self, op):
        if not re.fullmatch(r"operations/[A-Za-z0-9_.:=-]+", op):
            raise Deferred("INVALID_OPERATION")
        return self.request(op + ":wait", params={"timeout": "5s"})

    def lookup(self, name):
        row = self.request(name)
        if row is not None and row.get("name") != name:
            raise Deferred("RUNTIME_MISMATCH")
        return row

    def release(self, name):
        self.request(name, "DELETE", params={"allowMissing": "true"})


def save(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def reason(exc):
    return str(exc) if isinstance(exc, Deferred) else type(exc).__name__


def note(event, **fields):
    print(json.dumps(dict(event=event, **fields)), flush=True)


class Lease:
    """The controller holds an exclusive file lock until cleanup is verified."""

    def __init__(self, api, file, emit=note):
        self.api, self.file, self.emit = api, file, emit
        self.state = None

    def persist(self, **changes):
        self.state.update(changes)
        save(self.file, self.state)

    def restore(self):
        if not self.file.exists():
            return False
        state = json.loads(self.file.read_text(encoding="utf8"))
        rid = uuid.UUID(state["request"])
        if (
            state["project"] != self.api.project
            or rid.version != 4
            or state["name"] != "runtimes/xs-" + rid.hex
        ):
            raise Deferred("CHECK_PENDING_LEASE")
        self.state = state
        return True

    def _observe(self, op):
        if not op.get("done"):
            self.persist(operation=op["name"])
            return
        if "error" in op:
            code = op["error"].get("code")
            self.persist(phase="rejected")
            if any(
                isinstance(d, dict) and d.get("reason") == "NO_RUNTIMES"
                for d in op["error"].get("details", [])
            ):
                raise Deferred("NO_RUNTIMES")
            if code == 8:
                raise Deferred("RESOURCE_EXHAUSTED")
            raise Deferred("CREATE_CONFLICT" if code == 6 else "CREATE_REJECTED")
        if op.get("response", {}).get("name") != self.state["name"]:
            raise Deferred("RUNTIME_MISMATCH")
        self.persist(phase="allocated")

    def resolve(self, deadline, cancelled):
        # No second POST, even if the first response (including its operation ID)
        # was lost. Only our pre-recorded random name can resolve the uncertainty.
        while time.monotonic() < deadline and not cancelled():
            op = self.state.get("operation")
            try:
                if self.state["phase"] == "pending" and op:
                    self._observe(self.api.poll(op))
                if self.state["phase"] == "allocated" or not op:
                    row = self.api.lookup(self.state["name"])
                    if row is not None:
                        self.persist(phase="allocated")
                        return row
            except Deferred as exc:
                if str(exc) not in {
                    "UNAVAILABLE",
                    "TIMEOUT",
                    "READ_FAILED",
                    "RATE_LIMITED",
                    "HTTP_ERROR",
                }:
                    raise
            time.sleep(1)
        raise Deferred("CANCELLED" if cancelled() else "ASSIGNMENT_TIMEOUT")

    def reserve(self, stop):
        """Retry only a definitive capacity rejection, after checking both inventories."""
        deadline = time.monotonic() + 230
        for delay in (30, 60, None):
            try:
                return self.acquire(
                    stop.is_set, timeout=min(160, deadline - time.monotonic())
                )
            except Deferred as exc:
                if (
                    str(exc) != "NO_RUNTIMES"
                    or delay is None
                    or time.monotonic() + delay + 40 >= deadline
                ):
                    raise
                self.close()
                self.emit("waiting", reason="NO_RUNTIMES", seconds=delay)
                if stop.wait(delay):
                    raise Deferred("CANCELLED") from None

    def acquire(self, cancelled, timeout=160):
        if self.file.exists():
            raise Deferred("CLEANUP_PENDING")
        spec = self.api.spec()
        baseline = self.api.inventory()
        self.emit("baseline", **baseline)
        if baseline["instances"]:
            raise Deferred("ACCOUNT_IN_USE")
        if baseline["balance_cu"] <= 0:
            raise Deferred("NO_CREDITS")
        if cancelled():
            raise Deferred("CANCELLED")
        rid = uuid.uuid4()
        self.state = {}
        self.persist(
            request=str(rid),
            name="runtimes/xs-" + rid.hex,
            spec=spec,
            project=self.api.project,
            baseline=baseline,
            phase="pending",
            started=time.time(),
        )
        self.emit("requesting", accelerator="L4")
        deadline = time.monotonic() + timeout
        try:
            result = self.api.create(self.state)
        except Deferred as exc:
            if str(exc) in {
                "CREATE_REJECTED",
                "SERVICE_DISABLED",
                "PERMISSION_DENIED",
                "FORBIDDEN",
                "UNAUTHENTICATED",
                "USER_PROJECT_DENIED",
                "CONSUMER_INVALID",
                "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
            }:
                self.persist(phase="rejected")
                raise
            self.emit("reconciling", reason=reason(exc))
        else:
            self._observe(result)
        row = self.resolve(deadline, cancelled)
        if row.get("runtimeSpec", {}).get("accelerator") != "L4":
            raise Deferred("WRONG_CARD")
        self.emit(
            "allocated",
            accelerator="L4",
            elapsed_s=round(time.time() - self.state["started"], 2),
        )
        return row["connectionInfo"]

    def close(self, timeout=150):
        if not self.state:
            return
        end = time.monotonic() + timeout
        if self.state["phase"] == "pending":
            try:
                self.resolve(end, lambda: False)
            except Deferred:
                if self.state["phase"] != "rejected":
                    raise Deferred("CLEANUP_PENDING") from None
        name = self.state["name"]
        before = self.state["baseline"]
        while time.monotonic() < end:
            try:
                if (
                    self.state["phase"] == "allocated"
                    and self.api.lookup(name) is not None
                ):
                    self.api.release(name)
                    self.emit("releasing")
                if self.api.lookup(name) is None:
                    after = self.api.inventory()
                    if (
                        after["instances"] == before["instances"]
                        and after["rate_cu_hour"] == before["rate_cu_hour"]
                    ):
                        allocated = self.state["phase"] == "allocated"
                        self.file.unlink(missing_ok=True)
                        self.state = None
                        self.emit(
                            "released" if allocated else "no_allocation",
                            **after,
                            delta_cu=round(
                                before["balance_cu"] - after["balance_cu"], 6
                            ),
                        )
                        return
            except Exception as exc:  # noqa: BLE001 - always recheck within the cleanup budget
                self.emit("rechecking", reason=reason(exc))
            time.sleep(3)
        raise Deferred("CLEANUP_PENDING")
