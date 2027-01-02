"""Read-only Colab inventory. Exit 0 means diagnostics ran, never "go live".

Run with the Python that owns google-colab-cli, using an existing local login.
No auth prompt, credential export, runtime connection, or billing operations.
"""

import json
import logging
import math
import os
import re
import stat
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin

_GPUS = {"T4", "L4", "G4", "A100", "H100"}
_DEVICES = _GPUS | {"NONE", "V5E1", "V6E1"}
_REASONS = {
    "SERVICE_DISABLED",
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
    "PERMISSION_DENIED",
    "UNAUTHENTICATED",
    "BILLING_DISABLED",
    "RESOURCE_EXHAUSTED",
    "RATE_LIMIT_EXCEEDED",
    "USER_PROJECT_DENIED",
    "SERVICE_NOT_ACTIVATED",
    "CONSUMER_INVALID",
}
_FALLBACK = {
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    429: "RATE_LIMITED",
    503: "UNAVAILABLE",
    504: "TIMEOUT",
}


def configured_project():
    project = os.getenv("BLUE_COLAB_PROJECT", "").strip()
    if not project:
        config = Path.home() / ".config" / "colab-cli" / "xs-project"
        if config.is_file():
            project = config.read_text(encoding="utf8").strip()
    if project and not re.fullmatch(
        r"[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,20}", project
    ):
        raise ValueError("invalid quota project")
    return project


def reader(client, tunnel, project=""):
    routes = {
        "usage": urljoin(client.colab_domain, f"{tunnel}/ccu-info"),
        "assignments": urljoin(client.colab_domain, f"{tunnel}/assignments"),
        "public_api": urljoin(client.colab_public_api, "/v1beta/runtimes"),
    }

    def read(key):
        return client._issue_request(
            routes[key],
            method="GET",
            schema=dict,
            timeout=15,
            allow_redirects=False,
            headers={"x-goog-user-project": project}
            if project and key == "public_api"
            else None,
        )

    return read


def failure(exc):
    # Never mirror an exception, response, debug log, runtime name or unknown enum.
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None)
    if type(code) is not int or not 100 <= code <= 599:
        return {"reason": "READ_FAILED"}
    category = _FALLBACK.get(code, "HTTP_ERROR")
    try:
        err = response.json()["error"]
        labels = [
            d.get("reason") for d in err.get("details", []) if isinstance(d, dict)
        ]
        labels.append(err.get("status"))
        category = next(
            (v for v in labels if isinstance(v, str) and v in _REASONS), category
        )
    except (ValueError, TypeError, AttributeError, KeyError):
        pass
    return {"reason": category, "http": code}


def _read(read, key):
    try:
        result = read(key)
    except Exception as exc:  # noqa: BLE001 - never expose an SDK exception or response
        return {}, failure(exc)
    if not isinstance(result, dict):
        return {}, {"reason": "BAD_RESPONSE"}
    return result, {"reason": "OK"}


def _amount(value):
    return (
        round(value, 6)
        if type(value) in (int, float) and abs(value) < 1e12 and math.isfinite(value)
        else None
    )


def _cards(values):
    if not isinstance(values, list):
        return None
    return sorted({v for v in values if isinstance(v, str) and v in _GPUS})


def diagnose(read):
    usage, uinfo = _read(read, "usage")
    account, ainfo = _read(read, "assignments")
    public, pinfo = _read(read, "public_api")
    balance = _amount(usage.get("currentBalance"))
    rate = _amount(usage.get("consumptionRateHourly"))
    count = usage.get("assignmentsCount")
    if type(count) is not int or not 0 <= count < 10_000:
        count = None
    eligible = _cards(usage.get("eligibleGpus"))
    denied = _cards(usage.get("ineligibleGpus"))
    allowed = None
    if eligible is not None and "L4" in eligible:
        allowed = True
    if denied is not None and "L4" in denied:
        allowed = False if allowed is None else None

    entries = account.get("assignments")
    active = None
    cards = Counter()
    if isinstance(entries, list) and all(isinstance(e, dict) for e in entries):
        active = len(entries)
        for entry in entries:
            name = entry.get("accelerator")
            cards[name if isinstance(name, str) and name in _DEVICES else "OTHER"] += 1
    elif ainfo["reason"] == "OK":
        ainfo = {"reason": "BAD_RESPONSE"}
    if pinfo["reason"] == "OK":
        runtimes = public.get("runtimes", [])
        if not isinstance(runtimes, list) or not all(
            isinstance(r, dict) for r in runtimes
        ):
            pinfo = {"reason": "BAD_RESPONSE"}
        else:
            pinfo["listed"] = len(runtimes)

    if (
        active is None
        or count != active
        or balance is None
        or rate is None
        or rate < 0
        or (not active and rate > 0)
        or pinfo.get("listed", active) != active
    ):
        status = "CHECK_ACCOUNT"
    elif cards["L4"]:
        status = "L4_ASSIGNED_UNVERIFIED"
    elif active:
        status = "L4_NOT_ASSIGNED"
    else:
        status = "NO_ASSIGNMENTS"
    return {
        "status": status,
        "ready_to_broadcast": False,
        "capacity_verified": False,
        "usage": uinfo,
        "balance_cu": balance,
        "rate_cu_hour": rate,
        "eligible_gpus": eligible,
        "ineligible_gpus": denied,
        "l4_eligible": allowed,
        "assignment_list": ainfo,
        "usage_instances": count,
        "active_instances": active,
        "active_cards": dict(cards) if active is not None else None,
        "public_api": pinfo,
    }


def saved_login_check():
    from colab_cli import auth
    from colab_cli.client import TUN_ENDPOINT, Client, Prod
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials

    path = Path(auth.LEGACY_TOKEN_PATH)
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise PermissionError("unsafe login permissions")
    # A Google access token may be refreshed only in process memory. No save step.
    credentials = Credentials.from_authorized_user_file(str(path))
    quiet = logging.getLogger("colab-preflight-local")
    quiet.disabled = True
    with AuthorizedSession(credentials) as session:
        client = Client(Prod(), session, logger=quiet)
        return diagnose(reader(client, TUN_ENDPOINT, configured_project()))


def main():
    logging.disable(logging.CRITICAL)
    try:
        report = saved_login_check()
    except Exception as exc:  # noqa: BLE001 - never expose an SDK exception or response
        category = "LOCAL_CHECK_FAILED"
        if isinstance(exc, ImportError):
            category = "COLAB_CLI_REQUIRED"
        elif isinstance(exc, (FileNotFoundError, PermissionError)):
            category = "LOCAL_LOGIN_UNAVAILABLE"
        report = {
            "status": "CHECK_ACCOUNT",
            "ready_to_broadcast": False,
            "reason": category,
        }
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return 2 if report["status"] == "CHECK_ACCOUNT" else 0


if __name__ == "__main__":
    sys.exit(main())
