"""Only synthetic read-only transports. No Google dependency or network."""

import json
import unittest
from types import SimpleNamespace

from colab_preflight import diagnose, reader

SECRET = "never_forward_account_details"


class Problem(Exception):
    def __init__(self, code, category):
        super().__init__(SECRET)
        self.response = SimpleNamespace(
            status_code=code,
            json=lambda: {
                "error": {
                    "message": SECRET,
                    "details": [
                        {"reason": category, "metadata": {"private": SECRET}},
                    ],
                }
            },
        )


class Probe:
    colab_domain = "https://test.invalid"
    colab_public_api = "https://public.invalid"

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []
        self.headers = []

    def _issue_request(self, endpoint, method, **kw):
        if method != "GET" or kw["allow_redirects"] or kw["timeout"] > 20:
            raise AssertionError("unexpected operation")
        self.calls.append(endpoint)
        self.headers.append(kw.get("headers"))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


USAGE = {
    "currentBalance": 151.125,
    "consumptionRateHourly": 0.0,
    "assignmentsCount": 0,
    "eligibleGpus": ["L4", SECRET, "G4"],
    "ineligibleGpus": ["H100"],
    "private": SECRET,
}


class Preflight(unittest.TestCase):
    def run_probe(self, usage=USAGE, accounts=None, public=None):
        api = Probe(
            usage,
            accounts if accounts is not None else {"assignments": []},
            {} if public is None else public,
        )
        report = diagnose(reader(api, "/tun/m"))
        self.assertEqual(
            [u.split(".invalid")[-1] for u in api.calls],
            ["/tun/m/ccu-info", "/tun/m/assignments", "/v1beta/runtimes"],
        )
        self.assertNotIn(SECRET, json.dumps(report))
        self.assertNotIn("https", json.dumps(report))
        self.assertFalse(report["ready_to_broadcast"])
        return report

    def test_quota_project_only_for_public_api(self):
        api = Probe(USAGE, {"assignments": []}, {})
        diagnose(reader(api, "/tun/m", "project-123"))
        self.assertEqual(
            api.headers, [None, None, {"x-goog-user-project": "project-123"}]
        )

    def test_eligible_does_not_mean_allocated(self):
        r = self.run_probe(public=Problem(403, "SERVICE_DISABLED"))
        self.assertEqual(r["public_api"]["reason"], "SERVICE_DISABLED")
        self.assertEqual(r["public_api"]["http"], 403)
        self.assertEqual(r["status"], "NO_ASSIGNMENTS")
        self.assertEqual(r["eligible_gpus"], ["G4", "L4"])
        self.assertTrue(r["l4_eligible"])
        self.assertEqual(r["active_instances"], 0)

    def test_active_l4_is_not_proof_of_loaded_model(self):
        usage = dict(USAGE, assignmentsCount=1, consumptionRateHourly=2.73)
        r = self.run_probe(
            usage,
            {"assignments": [{"accelerator": "L4", "endpoint": SECRET}]},
            {"runtimes": [{"private": SECRET}]},
        )
        self.assertEqual(r["status"], "L4_ASSIGNED_UNVERIFIED")
        self.assertEqual(r["active_cards"], {"L4": 1})
        self.assertEqual(r["rate_cu_hour"], 2.73)
        self.assertEqual(r["public_api"]["listed"], 1)

    def test_unreliable_views_require_reconciliation(self):
        for args in [
            (dict(USAGE, assignmentsCount=1),),
            (dict(USAGE, consumptionRateHourly=2.73),),
            (USAGE, {"assignments": []}, {"runtimes": [{}]}),
            (USAGE, Problem(503, SECRET)),
            (Problem(401, SECRET),),
        ]:
            self.assertEqual(self.run_probe(*args)["status"], "CHECK_ACCOUNT")

    def test_do_not_print_error_details_or_unknown_device_names(self):
        r = self.run_probe(
            dict(USAGE, assignmentsCount=1, eligibleGpus=None),
            {"assignments": [{"accelerator": SECRET}]},
            Problem(403, SECRET),
        )
        self.assertIsNone(r["l4_eligible"])
        self.assertEqual(r["public_api"]["reason"], "FORBIDDEN")
        self.assertEqual(r["active_cards"], {"OTHER": 1})
        self.assertEqual(r["status"], "L4_NOT_ASSIGNED")

    def test_malformed_response_is_unknown(self):
        r = self.run_probe(
            {"currentBalance": float("nan"), "assignmentsCount": True},
            {"wrong": SECRET},
            {"runtimes": SECRET},
        )
        self.assertIsNone(r["balance_cu"])
        self.assertIsNone(r["active_instances"])
        self.assertEqual(r["status"], "CHECK_ACCOUNT")
        self.assertEqual(r["public_api"]["reason"], "BAD_RESPONSE")
