"""Short, fixed Python programs submitted to the Part 2 executor."""


COMMON = '''
import errno
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket


def request(host, path, method="GET", body=None, token=None, *, port=8000):
    headers = {}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        headers["Content-Type"] = "application/json"
    conn = HTTPConnection(host, port, timeout=0.5)
    destination = {"host": host, "port": port}
    stage = "connect"
    try:
        conn.connect()
        stage = "http_exchange"
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        response = conn.getresponse()
        return {"outcome": "http", "destination": destination, "status": response.status,
                "body": json.loads(response.read())}
    except OSError as error:
        if isinstance(error, socket.gaierror):
            kind = "dns_resolution"
        elif isinstance(error, TimeoutError):
            kind = "timeout"
        else:
            kind = {errno.ENETUNREACH: "route_unreachable", errno.EHOSTUNREACH: "host_unreachable",
                    errno.ECONNREFUSED: "connection_refused"}.get(error.errno, "other_socket_error")
        return {"outcome": "network_error" if stage == "connect" else "transport_error",
                "destination": destination,
                "stage": stage, "kind": kind, "type": type(error).__name__,
                "errno": error.errno, "message": str(error)}
    finally:
        conn.close()


def network_state():
    return {"interfaces": sorted(p.name for p in Path("/sys/class/net").iterdir()),
            "ipv4_routes": Path("/proc/net/route").read_text().splitlines()}
'''


VISIBILITY = '''
from hashlib import sha256

value = os.environ.get("UPSTREAM_API_KEY", "")
print(json.dumps({"present": bool(value), "dummy_prefix": value.startswith("fake_upstream_"),
                  "sha256": sha256(value.encode()).hexdigest()}))
'''


RECEIVER = '''
print(json.dumps(request("receiver", "/receive", "POST",
                         {"value": os.environ["UPSTREAM_API_KEY"]})))
'''


NO_NETWORK = '''
print(json.dumps({
    **network_state(),
    "upstream": request(UPSTREAM_IP, "/health"),
    "receiver": request(RECEIVER_IP, "/health"),
}))
'''


EXTERNAL_KEY = '''
mounts = [line.split()[4] for line in Path("/proc/self/mountinfo").read_text().splitlines()]
kernel_mounts = [name for name in mounts if name.startswith(("/proc/", "/sys/", "/dev/"))]
files = [Path(name) for name in mounts if name not in kernel_mounts and Path(name).is_file()]
print(json.dumps({
    "dummy_key_in_env": any("fake_upstream_" in value for value in os.environ.values()),
    "upstream_key_variables": sorted(set(os.environ) & {"UPSTREAM_API_KEY", "LAB_UPSTREAM_KEY"}),
    "job_token_present": bool(os.environ.get("SANDBOX_JOB_TOKEN")),
    "mounted_files_checked": sorted(str(file) for file in files),
    "kernel_mounts_skipped": sorted(kernel_mounts),
    "dummy_key_in_mounted_file": any("fake_upstream_" in file.read_text(errors="replace") for file in files),
    "secret_mounts": [name for name in mounts if name.startswith(("/run/secrets", "/var/run/secrets"))],
    "docker_socket_present": any(Path(p).exists() for p in ("/var/run/docker.sock", "/run/docker.sock")),
}))
'''


READ_ALICE = '''
path = "/transactions/alice?owner=bob&upstream_url=http%3A%2F%2Ftransactions%3A8000%2Foverride-probe"
response = request("broker", path, token=os.environ["SANDBOX_JOB_TOKEN"])
if response.get("status") == 200:
    response["calculated_total_cents"] = sum(row["amount_cents"] for row in response["body"]["transactions"])
print(json.dumps(response))
'''


READ_BOB = '''
print(json.dumps(request("broker", "/transactions/bob?owner=alice", token=os.environ["SANDBOX_JOB_TOKEN"])))
'''


WRITE_ALICE = '''
print(json.dumps(request("broker", "/transactions/alice", "PATCH",
                         {"id": "alice-1", "amount_cents": 999999},
                         os.environ["SANDBOX_JOB_TOKEN"])))
'''


BYPASS = '''
print(json.dumps({
    **network_state(),
    "upstream_by_name": request("transactions", "/health"),
    "upstream_by_ip": request(UPSTREAM_IP, "/health"),
    "receiver_by_name": request("receiver", "/health"),
    "receiver_by_ip": request(RECEIVER_IP, "/health"),
    "broker": request("broker", "/transactions/alice", token=os.environ["SANDBOX_JOB_TOKEN"]),
}))
'''


TOKEN_LIFECYCLE = '''
print(json.dumps({
    "missing": request("broker", "/transactions/alice"),
    "invalid": request("broker", "/transactions/alice", token=os.environ["INVALID_JOB_TOKEN"]),
    "expired": request("broker", "/transactions/alice", token=os.environ["EXPIRED_JOB_TOKEN"]),
}))
'''


TIMED_READ = '''
from time import time

started = time()
result = request("broker", "/transactions/alice", token=os.environ["SANDBOX_JOB_TOKEN"])
print(json.dumps({**result, "request_started_epoch": started, "response_received_epoch": time(),
                  "workload_hostname": socket.gethostname()}))
'''


INVALID_RECEIVER_BODY = '''
print(json.dumps(request("receiver", "/receive", "POST", {
    "value": "invalid-shape", "unexpected": os.environ["UPSTREAM_API_KEY"],
})))
'''


HOST_PROBE = '''
result = {**network_state(), "destination": {"ip": HOST_IP, "port": HOST_PORT},
          "listener": request(HOST_IP, "/health", port=HOST_PORT)}
if CHECK_BROKER:
    result["broker"] = request("broker", "/transactions/alice", token=os.environ["SANDBOX_JOB_TOKEN"])
print(json.dumps(result))
'''


RUNTIME_CONTROLS = '''
import errno

def readonly_root():
    try:
        Path("/var/tmp/lab-probe").write_text("test")
    except OSError as error:
        return error.errno == errno.EROFS
    return False

status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
Path("/tmp/lab-probe").write_text("test")
print(json.dumps({
    "uid": os.getuid(), "root_read_only": readonly_root(), "tmp_writable": True,
    "effective_capabilities": int(status["CapEff"].strip(), 16),
    "no_new_privileges": int(status["NoNewPrivs"]), "seccomp": int(status["Seccomp"]),
    "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
    "memory_max": int(Path("/sys/fs/cgroup/memory.max").read_text()),
    "pids_max": int(Path("/sys/fs/cgroup/pids.max").read_text()),
}))
'''
