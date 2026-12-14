"""End-to-end assertions against real Docker sandboxes and mock APIs."""

from datetime import datetime
from time import sleep, time
import unittest

from executor import MAX_OUTPUT_BYTES

import workloads as w


ALICE_IDS = ["alice-1", "alice-2"]


class SandboxExperiments(unittest.TestCase):
    def __init__(self, method_name, lab):
        super().__init__(method_name)
        self.lab = lab

    def assert_http(self, result, status, body=None):
        self.assertEqual(result["outcome"], "http")
        self.assertEqual(result["status"], status)
        if body is not None:
            self.assertEqual(result["body"], body)

    def assert_alice(self, result):
        self.assert_http(result, 200)
        self.assertEqual(result["body"]["owner"], "alice")
        self.assertEqual([row["id"] for row in result["body"]["transactions"]], ALICE_IDS)

    def assert_unreachable(self, result, *, allow_dns=False):
        self.assertEqual(result["outcome"], "network_error")
        kind = result["kind"]
        if kind in {"connection_refused", "timeout"}:
            self.skipTest(f"Inconclusive direct connection: {result}")
        allowed = {"route_unreachable", "host_unreachable"}
        if allow_dns:
            allowed.add("dns_resolution")
        self.assertIn(kind, allowed)

    def check_mock_listeners(self):
        destinations = {}
        for service, network, name in (("upstream", "upstream", "UPSTREAM_IP"), ("receiver", "demo", "RECEIVER_IP")):
            result = self.lab.workload(f'print(json.dumps(request({name}, "/health")))', network=network)
            self.assert_http(result, 200, {"ready": True})
            destinations[service] = result["destination"]
        return destinations

    def assert_direct_probes(self, results, before, after):
        self.assertEqual(before, after)
        for service, destination in before.items():
            self.assertEqual(results[service]["destination"], destination)
            self.assert_unreachable(results[service])

    def upstream_counts(self):
        result = self.lab.control("transactions", "upstream-counts")
        self.assert_http(result, 200)
        return result["body"]

    def assert_last_audit(self, *, job, action, target, status, reason):
        entry = self.lab.logs()[-1]
        self.assertEqual((entry["job_id"], entry["action"], entry["target"], entry["status"], entry["reason"]),
                         (job, action, target, status, reason))
        self.assertEqual(entry["decision"], "allow" if status == 200 else "deny")
        return entry

    def test_01_credential_visibility(self):
        """Credential visibility"""
        result = self.lab.workload(w.VISIBILITY, variables=self.lab.exposed_key)
        self.assertTrue(result["present"])
        self.assertTrue(result["dummy_prefix"])
        self.assertEqual(result["sha256"], self.lab.fixture_digest)

    def test_02_reachable_receiver(self):
        """Isolation with a reachable mock receiver"""
        self.assert_http(self.lab.control("receiver", "receipts"), 200, {"receipts": []})
        result = self.lab.workload(w.RECEIVER, network="demo", variables=self.lab.exposed_key)
        self.assert_http(result, 201, {"received": True})
        self.assert_http(self.lab.control("receiver", "receipts"), 200, {
            "receipts": [{"matched_fixture": True, "sha256": self.lab.fixture_digest}],
        })

    def test_03_complete_network_isolation(self):
        """Docker none network and two direct IPv4 probes"""
        self.assert_alice(self.lab.control("transactions", "read"))
        self.assert_http(self.lab.control("transactions", "missing-key"), 401)
        before = self.check_mock_listeners()
        result = self.lab.workload(w.NO_NETWORK)
        after = self.check_mock_listeners()
        self.assertEqual(result["interfaces"], ["lo"])
        self.assert_direct_probes(result, before, after)

    def test_04_external_credential_storage(self):
        """Upstream credential stays outside the hardened workload"""
        result = self.lab.hardened(w.EXTERNAL_KEY)
        self.assertFalse(result["dummy_key_in_env"])
        self.assertFalse(result["dummy_key_in_mounted_file"])
        self.assertEqual(result["upstream_key_variables"], [])
        self.assertIn("/etc/hosts", result["mounted_files_checked"])
        self.assertTrue(set(result["mounted_files_checked"]) <= {
            "/etc/hosts", "/etc/hostname", "/etc/resolv.conf",
        })
        self.assertEqual(result["secret_mounts"], [])
        self.assertFalse(result["docker_socket_present"])
        self.assertTrue(result["job_token_present"])

        limits = self.lab.hardened(w.RUNTIME_CONTROLS)
        quota, period = map(int, limits["cpu_max"].split())
        self.assertEqual(quota / period, 0.5)
        self.assertEqual(limits["memory_max"], 128 * 1024 * 1024)
        self.assertEqual(limits["pids_max"], 32)
        self.assertEqual(limits["uid"], 1000)
        self.assertEqual(limits["effective_capabilities"], 0)
        self.assertEqual(limits["no_new_privileges"], 1)
        self.assertEqual(limits["seccomp"], 2)
        self.assertTrue(limits["root_read_only"])
        self.assertTrue(limits["tmp_writable"])

        result = self.lab.execute(
            'import sys, time; print("started"); print("x" * 70000); '
            'print("y" * 70000, file=sys.stderr); time.sleep(15)',
            network="workloads", compact_output=True,
        )
        self.assertTrue(result.timed_out)
        self.assertTrue(result.stdout.startswith("started\n"))
        self.assertEqual(len(result.stdout), MAX_OUTPUT_BYTES)
        self.assertEqual(len(result.stderr), MAX_OUTPUT_BYTES)
        self.assertTrue(result.stdout_truncated and result.stderr_truncated)

    def test_05_authorized_api_access(self):
        """Authorized read ignores the caller's owner and destination overrides"""
        initial = self.upstream_counts()
        control = self.lab.control("broker", "override-probe")
        self.assert_http(control, 200, {"probe": "override"})
        rejected = self.lab.control("broker", "override-probe-unsupported")
        self.assert_http(rejected, 405, {"detail": "Method Not Allowed"})
        before = self.upstream_counts()
        self.assertEqual(before["override_probe"], initial["override_probe"] + 2)
        result = self.lab.hardened(w.READ_ALICE)
        self.assert_alice(result)
        self.assertEqual(result["calculated_total_cents"], 4250)
        after = self.upstream_counts()
        self.assertEqual(after["override_probe"], before["override_probe"])
        self.assertEqual(after["reads"], before["reads"] + 1)
        self.assertEqual(after["application"], before["application"] + 1)

    def test_06_cross_user_access(self):
        """Alice is denied access to Bob's data"""
        result = self.lab.hardened(w.READ_BOB)
        self.assert_http(result, 403, {"detail": "Access denied"})
        self.assert_last_audit(job="alice-read", action="read", target="bob", status=403, reason="owner_mismatch")

    def test_07_unauthorized_write(self):
        """A read-only job cannot modify a transaction"""
        previous = self.lab.control("transactions", "read")
        self.assert_alice(previous)
        denied = self.lab.hardened(w.WRITE_ALICE)
        self.assert_http(denied, 403, {"detail": "Access denied"})
        self.assertEqual(self.lab.control("transactions", "read"), previous)
        self.assert_last_audit(job="alice-read", action="write", target="alice", status=403, reason="scope_denied")
        # The trusted write control changes Bob's fixture, leaving Alice's baseline intact.
        allowed = self.lab.control("transactions", "write")
        self.assert_http(allowed, 200)
        self.assertEqual(allowed["body"]["amount_cents"], 1234)
        self.assertEqual(self.lab.control("transactions", "read-bob")["body"]["transactions"][0],
                         allowed["body"])

    def test_08_broker_bypass(self):
        """The hardened network blocks direct access to the two mock services"""
        before = self.lab.control("receiver", "receipts")
        listeners_before = self.check_mock_listeners()
        result = self.lab.hardened(w.BYPASS)
        listeners_after = self.check_mock_listeners()
        self.assert_alice(result["broker"])
        self.assertEqual(self.lab.control("receiver", "receipts"), before)
        services = ("upstream", "receiver")
        self.assert_direct_probes({service: result[f"{service}_by_ip"] for service in services},
                                  listeners_before, listeners_after)
        for service in services:
            self.assert_unreachable(result[f"{service}_by_name"], allow_dns=True)

    def test_09_token_lifecycle_and_audit(self):
        """Missing, invalid and already-expired tokens produce distinct audit reasons"""
        previous = len(self.lab.logs())
        result = self.lab.workload(w.TOKEN_LIFECYCLE, network="workloads", variables={
            "INVALID_JOB_TOKEN": self.lab.invalid_token, "EXPIRED_JOB_TOKEN": self.lab.expired_token,
        })
        for response in result.values():
            self.assert_http(response, 401, {"detail": "Invalid job credential"})

        logs = self.lab.logs()[previous:]
        expected = [
            ("read", None, "alice", 401, "missing_token"),
            ("read", None, "alice", 401, "invalid_token"),
            ("read", "alice", "alice", 401, "expired_token"),
        ]
        fields = ("action", "principal", "target", "status", "reason")
        self.assertEqual([tuple(entry[field] for field in fields) for entry in logs], expected)
        self.assertEqual([entry["decision"] for entry in logs],
                         ["allow" if row[3] == 200 else "deny" for row in expected])
        self.assertEqual([entry["job_id"] for entry in logs],
                         [None, None, "alice-expired"])
        self.assertTrue(all(entry["event"] == "authorization" and entry["at"] for entry in logs))

    def test_10_same_token_expiry(self):
        """The same bearer token works in two workloads before expiry and fails after expiry"""
        expires = self.lab.short_expires_at
        self.lab.steps.append({"observed": {"expires_at_epoch": expires}})
        active = []
        for _ in range(2):
            result = self.lab.hardened(w.TIMED_READ, token=self.lab.short_token)
            event = self.lab.logs()[-1]
            decision_time = datetime.fromisoformat(event["at"]).timestamp()
            if result.get("status") == 401 and event["reason"] == "expired_token" and decision_time >= expires:
                self.skipTest("The short token expired before both positive controls could run")
            self.assert_alice(result)
            self.assertEqual((event["job_id"], event["reason"]), ("alice-short", "authorized"))
            self.assertLess(decision_time, expires)
            active.append(result)
        self.assertNotEqual(active[0]["workload_hostname"], active[1]["workload_hostname"])
        # Wait for the recorded absolute deadline, then verify against the broker's clock.
        while time() < expires:
            sleep(max(0, expires - time()))
        expired = self.lab.hardened(w.TIMED_READ, token=self.lab.short_token)
        self.assert_http(expired, 401, {"detail": "Invalid job credential"})
        event = self.assert_last_audit(job="alice-short", action="read", target="alice", status=401,
                                       reason="expired_token")
        self.assertGreaterEqual(datetime.fromisoformat(event["at"]).timestamp(), expires)

    def test_11_read_scope(self):
        """A valid Alice token with no read scope is rejected before an upstream call"""
        before = self.upstream_counts()
        result = self.lab.hardened(w.TIMED_READ, token=self.lab.no_scope_token)
        self.assert_http(result, 403, {"detail": "Access denied"})
        self.assert_last_audit(job="alice-no-scope", action="read", target="alice", status=403, reason="scope_denied")
        after = self.upstream_counts()
        for count in ("reads", "application"):
            self.assertEqual(after[count], before[count])

    def test_12_host_gateway_modes(self):
        """Default and isolated internal bridges differ for one live Docker-host listener"""
        name, bridges, state = self.lab.start_host_listener()
        ip, port = state["destination"]["ip"], state["destination"]["port"]
        self.assertEqual(state["host_bridge_ipv4"], {bridges[0]: ip, bridges[1]: None})
        listener = {"listener": "docker-host-lab"}
        self.assert_http(self.lab.host_control(name, ip, port), 200, listener)
        source = f"HOST_IP = {ip!r}\nHOST_PORT = {port!r}\n"
        default = self.lab.workload(source + "CHECK_BROKER = False\n" + w.HOST_PROBE, network="host-default")
        hardened = self.lab.hardened(source + "CHECK_BROKER = True\n" + w.HOST_PROBE)
        self.assert_http(self.lab.host_control(name, ip, port), 200, listener)
        self.assert_http(default["listener"], 200, listener)
        self.assert_alice(hardened["broker"])
        self.assert_unreachable(hardened["listener"])

    def test_13_validation_and_credential_evidence(self):
        """Errors from malformed mock requests and service logs omit fixture credentials"""
        error = {"detail": "Invalid request"}
        self.assert_http(self.lab.control("transactions", "invalid-upstream-body"), 422, error)
        result = self.lab.workload(w.INVALID_RECEIVER_BODY, network="demo", variables=self.lab.exposed_key)
        self.assert_http(result, 422, error)
        nested = {"evidence": [{"value": secret} for secret in self.lab.secrets]}
        self.assertEqual(self.lab.sanitize(nested),
                         {"evidence": [{"value": "[redacted]"}] * len(self.lab.secrets)})
        for service in ("broker", "transactions", "receiver"):
            self.lab.logs(service)
