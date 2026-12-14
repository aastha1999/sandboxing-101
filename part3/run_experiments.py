"""Start a disposable Compose project, run the tests, and write evidence."""

from contextlib import redirect_stdout
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import platform
import secrets
import shlex
import subprocess
import sys
from time import monotonic, sleep, time
import unittest
from uuid import uuid4

import docker
from docker.errors import DockerException, NotFound
from requests.exceptions import RequestException

import workloads


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from executor import PYTHON_IMAGE, SandboxExecutionError  # noqa: E402
from sandbox import execute_workload  # noqa: E402
from test_experiments import SandboxExperiments  # noqa: E402


JOB_TTL_SECONDS = 120
EXPIRY_DEMO_TTL_SECONDS = 20
RUN_LABEL = "io.sandboxing101.part3.run"
GATEWAY_MODE = "com.docker.network.bridge.gateway_mode_ipv4"


def digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


class Lab:
    def __init__(self, report):
        self.report = report
        self.client = None
        self.compose_started = False
        self.project = "sandboxing101-part3-" + uuid4().hex[:10]
        self.env = dict(os.environ, COMPOSE_PROJECT_NAME=self.project, COMPOSE_DISABLE_ENV_FILE="1")
        self.compose = ["docker", "compose", "-p", self.project]
        self.upstream_key = "fake_upstream_" + secrets.token_hex(16)
        self.fixture_digest = digest(self.upstream_key)
        self.read_token = "demo_job_" + secrets.token_urlsafe(32)
        self.expired_token = "demo_job_" + secrets.token_urlsafe(32)
        self.short_token = "demo_job_" + secrets.token_urlsafe(32)
        self.no_scope_token = "demo_job_" + secrets.token_urlsafe(32)
        self.invalid_token = "demo_invalid_" + secrets.token_urlsafe(16)
        self.exposed_key = {"UPSTREAM_API_KEY": self.upstream_key}
        self.secrets = [self.upstream_key, self.read_token, self.expired_token, self.short_token,
                        self.no_scope_token, self.invalid_token]
        self.steps = self.report["setup"]
        self.targets = {}

    def redact(self, text):
        for value in self.secrets:
            text = text.replace(value, "[redacted]")
        return text

    def sanitize(self, value):
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, dict):
            return {self.redact(key): self.sanitize(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.sanitize(item) for item in value]
        return value

    def observe(self, value):
        clean = self.sanitize(value)
        self.steps[-1]["observed"] = clean
        if clean != value:
            raise RuntimeError("A raw lab credential appeared in structured evidence")
        return value

    def command(self, args, *, timeout=30, record=True):
        started = monotonic()
        result = subprocess.run(args, cwd=ROOT, env=self.env, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=timeout)
        if record:
            self.steps.append({"command": args, "exit_code": result.returncode,
                               "seconds": round(monotonic() - started, 3),
                               "stdout": self.redact(result.stdout), "stderr": self.redact(result.stderr)})
        if result.returncode:
            raise RuntimeError(self.redact(f"Command failed ({result.returncode}): "
                                           f"{shlex.join(args)}\n{result.stderr}"))
        return result.stdout

    def start(self):
        if not self.env.get("DOCKER_HOST"):
            self.env["DOCKER_HOST"] = self.command([
                "docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}",
            ], record=False).strip()
        # The CLI and SDK must both use the endpoint resolved above.
        self.env.pop("DOCKER_CONTEXT", None)
        self.client = docker.DockerClient(base_url=self.env["DOCKER_HOST"], timeout=5)
        version = json.loads(self.command(["docker", "version", "--format", "{{json .}}"]))
        compose_version = self.command(["docker", "compose", "version"]).strip()
        info = self.client.info()
        self.report["environment"].update({
            "docker_client": version["Client"]["Version"], "docker_engine": version["Server"]["Version"],
            "compose": compose_version, "engine_os": info["OperatingSystem"],
            "engine_arch": info["Architecture"], "kernel": info["KernelVersion"],
            "cgroup_version": info["CgroupVersion"], "python_image": PYTHON_IMAGE,
            "job_ttl_seconds": JOB_TTL_SECONDS, "expiry_demo_ttl_seconds": EXPIRY_DEMO_TTL_SECONDS,
            "compose_project": self.project,
        })
        try:
            self.client.images.get(PYTHON_IMAGE)
        except NotFound:
            self.command(["docker", "pull", PYTHON_IMAGE], timeout=180)
        image = self.client.images.get(PYTHON_IMAGE)
        self.report["environment"]["python_image_digests"] = image.attrs.get("RepoDigests", [])

        # Build first so the network or package cache cannot consume a job token's lifetime.
        self.compose_started = True
        self.command([*self.compose, "build", "broker"], timeout=300)
        now = int(time())
        self.short_expires_at = now + EXPIRY_DEMO_TTL_SECONDS
        jobs = {
            digest(self.read_token): {"id": "alice-read", "owner": "alice",
                                      "scopes": ["transactions:read"], "expires_at": now + JOB_TTL_SECONDS},
            digest(self.expired_token): {"id": "alice-expired", "owner": "alice",
                                         "scopes": ["transactions:read"], "expires_at": now - 1},
            digest(self.short_token): {"id": "alice-short", "owner": "alice",
                                       "scopes": ["transactions:read"], "expires_at": self.short_expires_at},
            digest(self.no_scope_token): {"id": "alice-no-scope", "owner": "alice",
                                          "scopes": [], "expires_at": now + JOB_TTL_SECONDS},
        }
        self.env.update(LAB_UPSTREAM_KEY=self.upstream_key, LAB_JOBS=json.dumps(jobs),
                        LAB_RECEIVER_DIGEST=self.fixture_digest)
        self.command([*self.compose, "up", "-d", "--no-build", "--wait", "--wait-timeout", "25"], timeout=45)
        for service, network in (("transactions", "upstream"), ("receiver", "demo")):
            container_id = self.command([*self.compose, "ps", "-q", service]).strip()
            container = self.client.containers.get(container_id)
            self.targets[service] = container.attrs["NetworkSettings"]["Networks"][
                f"{self.project}_{network}"]["IPAddress"]
        networks = {name: self.inspect_network(name) for name in ("workloads", "upstream", "demo")}
        self.report["environment"]["networks"] = networks
        self.report["environment"]["mock_addresses"] = self.targets
        if networks["workloads"]["Options"].get(GATEWAY_MODE) != "isolated":
            raise RuntimeError("The engine did not configure isolated IPv4 gateway mode")

    def inspect_network(self, name):
        network = json.loads(self.command(["docker", "network", "inspect", f"{self.project}_{name}"]))[0]
        if not network["Internal"] or network["Driver"] != "bridge" or network["EnableIPv6"]:
            raise RuntimeError(f"Expected an internal IPv4 Docker bridge for {name}")
        return {key: network[key] for key in ("Name", "Id", "Internal", "Driver", "EnableIPv6", "IPAM", "Options")}

    def start_host_listener(self):
        name = f"{self.project}_host-default"
        args = ["docker", "network", "create", "--driver", "bridge", "--internal",
                "--label", f"{RUN_LABEL}={self.project}", name]
        self.command(args)
        default = self.inspect_network("host-default")
        isolated = self.inspect_network("workloads")
        if default["Options"].get(GATEWAY_MODE, "nat") != "nat":
            raise RuntimeError("The engine's default IPv4 bridge gateway is not NAT mode")
        ip = default["IPAM"]["Config"][0]["Gateway"]
        bridges = ["br-" + network["Id"][:12] for network in (default, isolated)]
        command = ["python", "-I", "-B", "-u", "-c", (ROOT / "host_listener.py").read_text(), ip, *bridges]
        name = f"{self.project}-host-listener"
        step = {"operation": "Docker SDK: run trusted host listener", "network": "host", "container": name,
                "command": command}
        self.steps.append(step)
        container = self.client.containers.run(
            PYTHON_IMAGE, command, name=name, network_mode="host", detach=True, user="1000:1000",
            read_only=True, cap_drop=["ALL"], mem_limit="32m", pids_limit=8,
            security_opt=["no-new-privileges=true", "seccomp=builtin"], labels={RUN_LABEL: self.project},
        )
        deadline = monotonic() + 5
        while monotonic() < deadline:
            output = container.logs().decode("utf-8", "replace")
            if output:
                step["stdout"] = self.redact(output)
                state = json.loads(output.splitlines()[0])
                self.observe({"networks": {"default": default, "isolated": isolated}, **state})
                return name, bridges, state
            sleep(0.05)
        raise RuntimeError("Docker host listener did not report readiness")

    def host_control(self, name, host, port):
        code = ('import json, sys; from http.client import HTTPConnection; '
                'conn = HTTPConnection(sys.argv[1], int(sys.argv[2]), timeout=2); '
                'conn.request("GET", "/health"); response = conn.getresponse(); '
                'print(json.dumps({"outcome": "http", "status": response.status, '
                '"body": json.loads(response.read())})); conn.close()')
        output = self.command(["docker", "exec", name, "python", "-c", code, host, str(port)])
        return self.observe(json.loads(output))

    def execute(self, source, *, network=None, variables=None, compact_output=False):
        mode = f"{self.project}_{network}" if network else None
        started = monotonic()
        action = {"operation": "Part 3 sandbox via Docker SDK", "network": mode or "none",
                  "environment_names": sorted(variables or {}),
                  "command": ["python", "-I", "-B", "-u", "-c", source]}
        self.steps.append(action)
        try:
            result = execute_workload(self.client, source, network=mode, environment=variables,
                                      labels={RUN_LABEL: self.project})
        except Exception as error:
            action["error"] = self.redact(str(error))
            raise
        action.update(asdict(result), seconds=round(monotonic() - started, 3))
        action["stdout"], action["stderr"] = self.redact(result.stdout), self.redact(result.stderr)
        if compact_output:
            action["output_preview_only"] = True
            for stream in ("stdout", "stderr"):
                action[f"{stream}_bytes_retained"] = len(action[stream].encode("utf-8"))
                action[stream] = action[stream][:80]
        return result

    def workload(self, source, *, network=None, variables=None):
        target_constants = f'UPSTREAM_IP = {self.targets["transactions"]!r}\nRECEIVER_IP = {self.targets["receiver"]!r}\n'
        result = self.execute(target_constants + workloads.COMMON + source, network=network, variables=variables)
        if result.exit_code != 0 or result.timed_out or result.stdout_truncated:
            raise RuntimeError("Workload did not return a complete result. See its recorded stdout and stderr.")
        if any(secret in result.stdout or secret in result.stderr for secret in self.secrets):
            raise RuntimeError("A raw lab credential appeared in workload output")
        return self.observe(json.loads(result.stdout))

    def hardened(self, source, *, token=None):
        return self.workload(source, network="workloads", variables={"SANDBOX_JOB_TOKEN": token or self.read_token})

    def control(self, service, action):
        stdout = self.command([*self.compose, "exec", "-T", service, "python", "control.py", action])
        if self.redact(stdout) != stdout:
            raise RuntimeError("A raw lab credential appeared in a control response")
        return self.observe(json.loads(stdout))

    def logs(self, service="broker"):
        output = self.command([*self.compose, "logs", "--no-color", "--no-log-prefix", service])
        raw_found = any(secret in output for secret in self.secrets)
        self.steps[-1]["raw_credentials_detected"] = raw_found
        if raw_found:
            raise RuntimeError(f"A raw lab credential appeared in {service} logs")
        entries = [json.loads(line) for line in output.splitlines() if line.startswith('{"event":')]
        if self.sanitize(entries) != entries:
            raise RuntimeError(f"A raw lab credential appeared in parsed {service} logs")
        if service == "broker":
            self.report["audit_log"] = entries
        self.steps[-1]["observed"] = {"audit_events": len(entries), "raw_credentials_detected": raw_found}
        return entries

    def cleanup(self):
        self.steps = self.report["cleanup"]
        if self.client is None:
            return
        try:
            if self.compose_started:
                # Remove only containers labeled with this exact randomly chosen run ID.
                for container in self.client.containers.list(all=True, filters={"label": f"{RUN_LABEL}={self.project}"}):
                    container.remove(force=True, v=True)
                self.command([*self.compose, "down", "--volumes", "--remove-orphans", "--rmi", "all"], timeout=45)
                for network in self.client.networks.list(filters={"label": f"{RUN_LABEL}={self.project}"}):
                    self.command(["docker", "network", "rm", network.id])
            project_label = f"com.docker.compose.project={self.project}"
            leftovers = {
                "sandbox_containers": len(self.client.containers.list(all=True, filters={"label": f"{RUN_LABEL}={self.project}"})),
                "compose_containers": len(self.client.containers.list(all=True, filters={"label": project_label})),
                "networks": len(self.client.networks.list(filters={"label": project_label})),
                "comparison_networks": len(self.client.networks.list(filters={"label": f"{RUN_LABEL}={self.project}"})),
                "volumes": len(self.client.volumes.list(filters={"label": project_label})),
                "lab_images": len(self.client.images.list(name=f"{self.project}-lab")),
            }
            self.report["leftovers"] = leftovers
            if any(leftovers.values()):
                raise RuntimeError("Some lab resources remain after cleanup")
        finally:
            self.client.close()


class EvidenceResult(unittest.TextTestResult):
    def startTest(self, test):
        self.entry = test.lab.report["experiments"][test._testMethodName]
        self.entry["status"] = "running"
        test.lab.steps = self.entry["evidence"]
        super().startTest(test)

    def addSuccess(self, test):
        self.entry["status"] = "passed"
        super().addSuccess(test)

    def addFailure(self, test, error):
        self.entry.update(status="failed", error=test.lab.redact(str(error[1])))
        super().addFailure(test, error)

    def addError(self, test, error):
        self.entry.update(status="error", error=test.lab.redact(str(error[1])))
        super().addError(test, error)

    def addSkip(self, test, reason):
        self.entry.update(status="unverified", error=test.lab.redact(reason))
        super().addSkip(test, reason)


def json_block(value):
    return "```json\n" + json.dumps(value, indent=2, ensure_ascii=False) + "\n```"


NOTES = {
    "01": (
        "A workload can read a key injected into its environment.",
        "Docker none network and a dummy key in the workload environment.",
        "The workload read the exact fixture, as shown by the matching digest.",
        "This checks deliberate injection in one workload.",
    ),
    "02": (
        "A reachable receiver can accept a value from an isolated process.",
        "Demo bridge and a mock receiver that accepts this run's fixture.",
        "The receiver recorded the same fixture digest after the request.",
        "Only the local mock path was tested.",
    ),
    "03": (
        "The none network prevents reaching the two mock listeners.",
        "Loopback-only workload and authorized checks to the same IPs and ports before and after.",
        "The listener controls succeeded and the workload's direct probes failed at connect time.",
        "The experiment covers two local IPv4 destinations.",
    ),
    "04": (
        "The hardened job gets a broker token while the upstream key stays with trusted services.",
        "Inspect the environment and named mounted files. Check the existing executor limits.",
        "The job received a scoped token, and the upstream key was absent from the places checked.",
        "The file scan covers the listed mounts. Executor controls are observed for these workloads.",
    ),
    "05": (
        "The broker chooses the account and destination from trusted configuration.",
        "Alice's valid token, conflicting owner and URL parameters, and a live request counter on the "
        "broker's upstream network.",
        "Alice's read added one upstream request. The override endpoint counted zero additional requests.",
        "The test covers one override, and the fixed destination is established by source inspection.",
    ),
    "06": (
        "Alice's credential cannot read Bob's transactions.",
        "Request Bob's path while supplying Alice in a query parameter.",
        "The broker rejected the request and audited an owner mismatch.",
        "This checks one pair of synthetic users.",
    ),
    "07": (
        "The read-only job cannot update a transaction.",
        "Attempt a write through the broker, then read Alice's state again and exercise a trusted write on "
        "Bob's fixture.",
        "The denial left Alice's state unchanged while the trusted write worked.",
        "The trusted write deliberately uses a different fixture.",
    ),
    "08": (
        "The hardened workload reaches the broker while direct mock access fails.",
        "Isolated IPv4 workload bridge, name and exact-IP probes, eligible-network controls before and "
        "after, and a same-workload broker request.",
        "The direct mock connections failed while the broker returned Alice's transactions.",
        "The probes cover two local services. A timeout or connection refusal is treated as inconclusive.",
    ),
    "09": (
        "Missing, invalid and already-expired credentials are rejected.",
        "Send separate missing, unknown and pre-expired credentials to the same route.",
        "The HTTP responses were generic and the broker audit distinguished each reason.",
        "These fixtures alone do not demonstrate a live expiry transition.",
    ),
    "10": (
        "One bearer token can be reused before expiry and is rejected once its deadline passes.",
        "Run this case first. Use one short fixture in separate Docker workloads, compare broker timestamps "
        "to the configured epoch, then retry after the deadline.",
        "Two distinct workloads received successful reads on the same token before expiry. The later request "
        "received 401.",
        "This demonstrates bearer reuse and expiry without testing clock skew or revocation.",
    ),
    "11": (
        "A valid Alice token without the read scope cannot read Alice's data.",
        "Same owner, valid unexpired credential, no scopes, and snapshots of upstream request counters.",
        "The broker returned 403 with scope_denied and the upstream application and read counters stayed "
        "unchanged.",
        "The counters describe the trusted mock upstream in this run.",
    ),
    "12": (
        "An internal default bridge can reach its host-side address. The isolated workload cannot reach the "
        "same listener.",
        "Bind one listener to the default bridge IPv4 address in the Linux Docker host namespace. Inspect "
        "both bridge interfaces and probe the same IP and port.",
        "Host and default-bridge requests succeeded. The isolated workload could still read through the "
        "broker and could not connect to that listener.",
        "The isolated bridge had no host IPv4 address to use as an equivalent listener binding. The "
        "comparison establishes reachability to one specific live address, with no public, macOS host or "
        "external DNS probes.",
    ),
    "13": (
        "The tested validation errors and service logs omit fixture credentials.",
        "Malformed mock API requests with fixture values, generic error responses, and a scan of the three "
        "Compose service logs.",
        "Both APIs returned generic validation responses and the scanned service logs contained no raw "
        "fixture credentials.",
        "The check covers this run's known fixture values. It does not detect arbitrary secrets or every "
        "transformed representation.",
    ),
}


def write_evidence(report, lab):
    report = lab.sanitize(report)
    report["credential_verification"] = {"raw_fixture_values_checked": len(lab.secrets),
                                         "raw_matches_in_rendered_artifacts": 0}
    items = report["experiments"]
    lines = [
        "# Part 3 observed results", "", f"Run at {report['started_at']} with `make experiment`.",
        "See [results.json](results.json) for the captured commands, stdout, stderr, and per-workload exit status.",
        "Both rendered files were checked against every generated raw fixture value before writing.",
        "", "## Previous run and changes", "",
        "The 2026-12-13 UTC baseline passed 9 tests on Docker Engine 29.5.2 and Compose v5.8.1. "
        "It observed the fixture reaching the local receiver, Alice's 4,250-cent result, denied cross-user and write "
        "requests, direct mock connection failures, and rejection of a pre-expired token. "
        "It used the default internal workload bridge and did not measure host reachability, a live expiry transition, "
        "a same-owner read without scope, or requests sent to a reachable override endpoint.",
        "", "## Environment", "", json_block(report["environment"]),
        "", "## Test counts", "", json_block(report["test_counts"]), "", "## Experiment outcomes",
    ]
    if report.get("setup_error"):
        lines.extend(["", "Setup failed. The experiments below were unverified.", "", json_block(report["setup_error"])])
    for name, item in items.items():
        number = name.split("_")[1]
        hypothesis, configuration, conclusion, limitation = NOTES[number]
        lines.extend(["", f"### {int(number)}. {item['name']} · {item['status']}", "",
                      f"**Hypothesis.** {hypothesis}", "", f"**Configuration.** {configuration}", "",
                      f"**Conclusion.** {conclusion if item['status'] == 'passed' else 'The hypothesis was not verified in this run.'}",
                      "", f"**Limitation.** {limitation}"])
        if item.get("error"):
            lines.extend(["", json_block(item["error"])])
        evidence = [step["observed"] for step in item["evidence"] if "observed" in step]
        evidence.extend({key: step[key] for key in ("timed_out", "stdout_truncated", "stderr_truncated",
                                                   "stdout_bytes_retained", "stderr_bytes_retained")}
                        for step in item["evidence"] if step.get("output_preview_only"))
        if evidence:
            lines.extend(["", "**Actual observations**", "", json_block(evidence)])
    lines.extend(["", "## Audit and cleanup", "", json_block({
        "audit_log": report["audit_log"], "leftovers": report.get("leftovers"),
        "cleanup_error": report.get("cleanup_error"),
    }), ""])
    payloads = {"results.json": json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                "RESULTS.md": "\n".join(lines)}
    if any(lab.redact(payload) != payload for payload in payloads.values()):
        raise RuntimeError("Rendered evidence contains a raw fixture credential")
    for name, payload in payloads.items():
        (ROOT / name).write_text(payload)


def main():
    names = unittest.defaultTestLoader.getTestCaseNames(SandboxExperiments)
    report = {
        "started_at": datetime.now(timezone.utc).isoformat(), "command": "make experiment",
        "environment": {"host": f"{platform.system()} {platform.machine()}", "python": platform.python_version()},
        "setup": [], "cleanup": [], "audit_log": [],
        "experiments": {name: {"name": getattr(SandboxExperiments, name).__doc__,
                               "status": "unverified", "evidence": []} for name in names},
    }
    lab = Lab(report)
    output = io.StringIO()
    try:
        lab.start()
        ordered = sorted(names, key=lambda name: (name != "test_10_same_token_expiry", name))
        suite = unittest.TestSuite(SandboxExperiments(name, lab) for name in ordered)
        with redirect_stdout(output):
            unittest.TextTestRunner(stream=output, verbosity=2, resultclass=EvidenceResult).run(suite)
    except (DockerException, RequestException, OSError, subprocess.SubprocessError,
            SandboxExecutionError, RuntimeError, KeyboardInterrupt) as error:
        report["setup_error"] = lab.redact(str(error)) or type(error).__name__
    finally:
        try:
            lab.cleanup()
        except (DockerException, RequestException, OSError, subprocess.SubprocessError, RuntimeError) as error:
            report["cleanup_error"] = lab.redact(str(error))
        report["test_output"] = lab.redact(output.getvalue())
        for name, item in report["experiments"].items():
            if item["status"] == "running":
                item["status"] = "unverified"
            hypothesis, configuration, conclusion, limitation = NOTES[name.split("_")[1]]
            item.update(hypothesis=hypothesis, configuration=configuration, limitation=limitation,
                        conclusion=conclusion if item["status"] == "passed" else "Unverified in this run")
        report["test_counts"] = {state: sum(item["status"] == state for item in report["experiments"].values())
                                 for state in ("passed", "failed", "error", "unverified")}
        write_evidence(report, lab)
    print(report["test_output"], end="")
    for key in ("setup_error", "cleanup_error"):
        if report.get(key):
            print(f"{key}: {report[key]}", file=sys.stderr)
    print("Evidence written to part3/RESULTS.md and part3/results.json")
    all_passed = report["test_counts"]["passed"] == len(names)
    return 0 if all_passed and not (report.get("setup_error") or report.get("cleanup_error")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
