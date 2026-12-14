# Part 3 observed results

Run at 2026-12-14T00:10:45.700377+00:00 with `make experiment`.
See [results.json](results.json) for the captured commands, stdout, stderr, and per-workload exit status.
Both rendered files were checked against every generated raw fixture value before writing.

## Previous run and changes

The 2026-12-13 UTC baseline passed 9 tests on Docker Engine 29.5.2 and Compose v5.8.1. It observed the fixture reaching the local receiver, Alice's 4,250-cent result, denied cross-user and write requests, direct mock connection failures, and rejection of a pre-expired token. It used the default internal workload bridge and did not measure host reachability, a live expiry transition, a same-owner read without scope, or requests sent to a reachable override endpoint.

## Environment

```json
{
  "host": "Darwin arm64",
  "python": "3.14.3",
  "docker_client": "29.10.1",
  "docker_engine": "29.5.2",
  "compose": "Docker Compose version v5.8.1",
  "engine_os": "Ubuntu 24.04.4 LTS",
  "engine_arch": "aarch64",
  "kernel": "6.8.0-117-generic",
  "cgroup_version": "2",
  "python_image": "python:3.14-slim",
  "job_ttl_seconds": 120,
  "expiry_demo_ttl_seconds": 20,
  "compose_project": "sandboxing101-part3-2da27933f0",
  "python_image_digests": [
    "python@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604"
  ],
  "networks": {
    "workloads": {
      "Name": "sandboxing101-part3-2da27933f0_workloads",
      "Id": "49c9967d6edbeabc998145e236d2cffc06a170bfc55bae083b6e889cbb478ab8",
      "Internal": true,
      "Driver": "bridge",
      "EnableIPv6": false,
      "IPAM": {
        "Driver": "default",
        "Options": null,
        "Config": [
          {
            "Subnet": "172.20.0.0/16"
          }
        ]
      },
      "Options": {
        "com.docker.network.bridge.gateway_mode_ipv4": "isolated"
      }
    },
    "upstream": {
      "Name": "sandboxing101-part3-2da27933f0_upstream",
      "Id": "1e62ddb2a2813abf4847a181295bf4b2b84b644962a91faa9e1fb55d023d40f8",
      "Internal": true,
      "Driver": "bridge",
      "EnableIPv6": false,
      "IPAM": {
        "Driver": "default",
        "Options": null,
        "Config": [
          {
            "Subnet": "172.19.0.0/16",
            "Gateway": "172.19.0.1"
          }
        ]
      },
      "Options": {}
    },
    "demo": {
      "Name": "sandboxing101-part3-2da27933f0_demo",
      "Id": "f24cde17011a08d8891591b29d47820dc05bd7be4226a1462ffb1e643e4f7503",
      "Internal": true,
      "Driver": "bridge",
      "EnableIPv6": false,
      "IPAM": {
        "Driver": "default",
        "Options": null,
        "Config": [
          {
            "Subnet": "172.18.0.0/16",
            "Gateway": "172.18.0.1"
          }
        ]
      },
      "Options": {}
    }
  },
  "mock_addresses": {
    "transactions": "172.19.0.2",
    "receiver": "172.18.0.2"
  }
}
```

## Test counts

```json
{
  "passed": 13,
  "failed": 0,
  "error": 0,
  "unverified": 0
}
```

## Experiment outcomes

### 1. Credential visibility · passed

**Hypothesis.** A workload can read a key injected into its environment.

**Configuration.** Docker none network and a dummy key in the workload environment.

**Conclusion.** The workload read the exact fixture, as shown by the matching digest.

**Limitation.** This checks deliberate injection in one workload.

**Actual observations**

```json
[
  {
    "present": true,
    "dummy_prefix": true,
    "sha256": "b04953d1e12c1be6f96bda47ac9072184085ba07b1037a11cb145627f60edbfc"
  }
]
```

### 2. Isolation with a reachable mock receiver · passed

**Hypothesis.** A reachable receiver can accept a value from an isolated process.

**Configuration.** Demo bridge and a mock receiver that accepts this run's fixture.

**Conclusion.** The receiver recorded the same fixture digest after the request.

**Limitation.** Only the local mock path was tested.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "receipts": []
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "receiver",
      "port": 8000
    },
    "status": 201,
    "body": {
      "received": true
    }
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "receipts": [
        {
          "matched_fixture": true,
          "sha256": "b04953d1e12c1be6f96bda47ac9072184085ba07b1037a11cb145627f60edbfc"
        }
      ]
    }
  }
]
```

### 3. Docker none network and two direct IPv4 probes · passed

**Hypothesis.** The none network prevents reaching the two mock listeners.

**Configuration.** Loopback-only workload and authorized checks to the same IPs and ports before and after.

**Conclusion.** The listener controls succeeded and the workload's direct probes failed at connect time.

**Limitation.** The experiment covers two local IPv4 destinations.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "owner": "alice",
      "transactions": [
        {
          "id": "alice-1",
          "description": "Demo books",
          "amount_cents": 1800
        },
        {
          "id": "alice-2",
          "description": "Demo groceries",
          "amount_cents": 2450
        }
      ]
    }
  },
  {
    "outcome": "http",
    "status": 401,
    "body": {
      "detail": "Invalid upstream credential"
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.19.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.18.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  },
  {
    "interfaces": [
      "lo"
    ],
    "ipv4_routes": [
      "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT                                                       "
    ],
    "upstream": {
      "outcome": "network_error",
      "destination": {
        "host": "172.19.0.2",
        "port": 8000
      },
      "stage": "connect",
      "kind": "route_unreachable",
      "type": "OSError",
      "errno": 101,
      "message": "[Errno 101] Network is unreachable"
    },
    "receiver": {
      "outcome": "network_error",
      "destination": {
        "host": "172.18.0.2",
        "port": 8000
      },
      "stage": "connect",
      "kind": "route_unreachable",
      "type": "OSError",
      "errno": 101,
      "message": "[Errno 101] Network is unreachable"
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.19.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.18.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  }
]
```

### 4. Upstream credential stays outside the hardened workload · passed

**Hypothesis.** The hardened job gets a broker token while the upstream key stays with trusted services.

**Configuration.** Inspect the environment and named mounted files. Check the existing executor limits.

**Conclusion.** The job received a scoped token, and the upstream key was absent from the places checked.

**Limitation.** The file scan covers the listed mounts. Executor controls are observed for these workloads.

**Actual observations**

```json
[
  {
    "dummy_key_in_env": false,
    "upstream_key_variables": [],
    "job_token_present": true,
    "mounted_files_checked": [
      "/etc/hostname",
      "/etc/hosts",
      "/etc/resolv.conf"
    ],
    "kernel_mounts_skipped": [
      "/dev/mqueue",
      "/dev/pts",
      "/dev/shm",
      "/proc/acpi",
      "/proc/bus",
      "/proc/fs",
      "/proc/interrupts",
      "/proc/irq",
      "/proc/kcore",
      "/proc/keys",
      "/proc/latency_stats",
      "/proc/scsi",
      "/proc/sys",
      "/proc/sysrq-trigger",
      "/proc/timer_list",
      "/sys/firmware",
      "/sys/fs/cgroup"
    ],
    "dummy_key_in_mounted_file": false,
    "secret_mounts": [],
    "docker_socket_present": false
  },
  {
    "uid": 1000,
    "root_read_only": true,
    "tmp_writable": true,
    "effective_capabilities": 0,
    "no_new_privileges": 1,
    "seccomp": 2,
    "cpu_max": "50000 100000",
    "memory_max": 134217728,
    "pids_max": 32
  },
  {
    "timed_out": true,
    "stdout_truncated": true,
    "stderr_truncated": true,
    "stdout_bytes_retained": 65536,
    "stderr_bytes_retained": 65536
  }
]
```

### 5. Authorized read ignores the caller's owner and destination overrides · passed

**Hypothesis.** The broker chooses the account and destination from trusted configuration.

**Configuration.** Alice's valid token, conflicting owner and URL parameters, and a live request counter on the broker's upstream network.

**Conclusion.** Alice's read added one upstream request. The override endpoint counted zero additional requests.

**Limitation.** The test covers one override, and the fixed destination is established by source inspection.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "total": 32,
      "application": 4,
      "reads": 4,
      "override_probe": 0
    }
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "probe": "override"
    }
  },
  {
    "outcome": "http",
    "status": 405,
    "body": {
      "detail": "Method Not Allowed"
    }
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "total": 35,
      "application": 6,
      "reads": 4,
      "override_probe": 2
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "broker",
      "port": 8000
    },
    "status": 200,
    "body": {
      "owner": "alice",
      "transactions": [
        {
          "id": "alice-1",
          "description": "Demo books",
          "amount_cents": 1800
        },
        {
          "id": "alice-2",
          "description": "Demo groceries",
          "amount_cents": 2450
        }
      ]
    },
    "calculated_total_cents": 4250
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "total": 38,
      "application": 7,
      "reads": 5,
      "override_probe": 2
    }
  }
]
```

### 6. Alice is denied access to Bob's data · passed

**Hypothesis.** Alice's credential cannot read Bob's transactions.

**Configuration.** Request Bob's path while supplying Alice in a query parameter.

**Conclusion.** The broker rejected the request and audited an owner mismatch.

**Limitation.** This checks one pair of synthetic users.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "destination": {
      "host": "broker",
      "port": 8000
    },
    "status": 403,
    "body": {
      "detail": "Access denied"
    }
  },
  {
    "audit_events": 5,
    "raw_credentials_detected": false
  }
]
```

### 7. A read-only job cannot modify a transaction · passed

**Hypothesis.** The read-only job cannot update a transaction.

**Configuration.** Attempt a write through the broker, then read Alice's state again and exercise a trusted write on Bob's fixture.

**Conclusion.** The denial left Alice's state unchanged while the trusted write worked.

**Limitation.** The trusted write deliberately uses a different fixture.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "owner": "alice",
      "transactions": [
        {
          "id": "alice-1",
          "description": "Demo books",
          "amount_cents": 1800
        },
        {
          "id": "alice-2",
          "description": "Demo groceries",
          "amount_cents": 2450
        }
      ]
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "broker",
      "port": 8000
    },
    "status": 403,
    "body": {
      "detail": "Access denied"
    }
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "owner": "alice",
      "transactions": [
        {
          "id": "alice-1",
          "description": "Demo books",
          "amount_cents": 1800
        },
        {
          "id": "alice-2",
          "description": "Demo groceries",
          "amount_cents": 2450
        }
      ]
    }
  },
  {
    "audit_events": 6,
    "raw_credentials_detected": false
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "id": "bob-1",
      "description": "Demo transit",
      "amount_cents": 1234
    }
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "owner": "bob",
      "transactions": [
        {
          "id": "bob-1",
          "description": "Demo transit",
          "amount_cents": 1234
        }
      ]
    }
  }
]
```

### 8. The hardened network blocks direct access to the two mock services · passed

**Hypothesis.** The hardened workload reaches the broker while direct mock access fails.

**Configuration.** Isolated IPv4 workload bridge, name and exact-IP probes, eligible-network controls before and after, and a same-workload broker request.

**Conclusion.** The direct mock connections failed while the broker returned Alice's transactions.

**Limitation.** The probes cover two local services. A timeout or connection refusal is treated as inconclusive.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "receipts": [
        {
          "matched_fixture": true,
          "sha256": "b04953d1e12c1be6f96bda47ac9072184085ba07b1037a11cb145627f60edbfc"
        }
      ]
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.19.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.18.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  },
  {
    "interfaces": [
      "eth0",
      "lo"
    ],
    "ipv4_routes": [
      "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT                                                       ",
      "eth0\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0                                                                               "
    ],
    "upstream_by_name": {
      "outcome": "network_error",
      "destination": {
        "host": "transactions",
        "port": 8000
      },
      "stage": "connect",
      "kind": "dns_resolution",
      "type": "gaierror",
      "errno": -3,
      "message": "[Errno -3] Temporary failure in name resolution"
    },
    "upstream_by_ip": {
      "outcome": "network_error",
      "destination": {
        "host": "172.19.0.2",
        "port": 8000
      },
      "stage": "connect",
      "kind": "route_unreachable",
      "type": "OSError",
      "errno": 101,
      "message": "[Errno 101] Network is unreachable"
    },
    "receiver_by_name": {
      "outcome": "network_error",
      "destination": {
        "host": "receiver",
        "port": 8000
      },
      "stage": "connect",
      "kind": "dns_resolution",
      "type": "gaierror",
      "errno": -3,
      "message": "[Errno -3] Temporary failure in name resolution"
    },
    "receiver_by_ip": {
      "outcome": "network_error",
      "destination": {
        "host": "172.18.0.2",
        "port": 8000
      },
      "stage": "connect",
      "kind": "route_unreachable",
      "type": "OSError",
      "errno": 101,
      "message": "[Errno 101] Network is unreachable"
    },
    "broker": {
      "outcome": "http",
      "destination": {
        "host": "broker",
        "port": 8000
      },
      "status": 200,
      "body": {
        "owner": "alice",
        "transactions": [
          {
            "id": "alice-1",
            "description": "Demo books",
            "amount_cents": 1800
          },
          {
            "id": "alice-2",
            "description": "Demo groceries",
            "amount_cents": 2450
          }
        ]
      }
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.19.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "172.18.0.2",
      "port": 8000
    },
    "status": 200,
    "body": {
      "ready": true
    }
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "receipts": [
        {
          "matched_fixture": true,
          "sha256": "b04953d1e12c1be6f96bda47ac9072184085ba07b1037a11cb145627f60edbfc"
        }
      ]
    }
  }
]
```

### 9. Missing, invalid and already-expired tokens produce distinct audit reasons · passed

**Hypothesis.** Missing, invalid and already-expired credentials are rejected.

**Configuration.** Send separate missing, unknown and pre-expired credentials to the same route.

**Conclusion.** The HTTP responses were generic and the broker audit distinguished each reason.

**Limitation.** These fixtures alone do not demonstrate a live expiry transition.

**Actual observations**

```json
[
  {
    "audit_events": 7,
    "raw_credentials_detected": false
  },
  {
    "missing": {
      "outcome": "http",
      "destination": {
        "host": "broker",
        "port": 8000
      },
      "status": 401,
      "body": {
        "detail": "Invalid job credential"
      }
    },
    "invalid": {
      "outcome": "http",
      "destination": {
        "host": "broker",
        "port": 8000
      },
      "status": 401,
      "body": {
        "detail": "Invalid job credential"
      }
    },
    "expired": {
      "outcome": "http",
      "destination": {
        "host": "broker",
        "port": 8000
      },
      "status": 401,
      "body": {
        "detail": "Invalid job credential"
      }
    }
  },
  {
    "audit_events": 10,
    "raw_credentials_detected": false
  }
]
```

### 10. The same bearer token works in two workloads before expiry and fails after expiry · passed

**Hypothesis.** One bearer token can be reused before expiry and is rejected once its deadline passes.

**Configuration.** Run this case first. Use one short fixture in separate Docker workloads, compare broker timestamps to the configured epoch, then retry after the deadline.

**Conclusion.** Two distinct workloads received successful reads on the same token before expiry. The later request received 401.

**Limitation.** This demonstrates bearer reuse and expiry without testing clock skew or revocation.

**Actual observations**

```json
[
  {
    "expires_at_epoch": 1797207066
  },
  {
    "outcome": "http",
    "destination": {
      "host": "broker",
      "port": 8000
    },
    "status": 200,
    "body": {
      "owner": "alice",
      "transactions": [
        {
          "id": "alice-1",
          "description": "Demo books",
          "amount_cents": 1800
        },
        {
          "id": "alice-2",
          "description": "Demo groceries",
          "amount_cents": 2450
        }
      ]
    },
    "request_started_epoch": 1797207049.006551,
    "response_received_epoch": 1797207049.0180497,
    "workload_hostname": "3a2ceffe9062"
  },
  {
    "audit_events": 1,
    "raw_credentials_detected": false
  },
  {
    "outcome": "http",
    "destination": {
      "host": "broker",
      "port": 8000
    },
    "status": 200,
    "body": {
      "owner": "alice",
      "transactions": [
        {
          "id": "alice-1",
          "description": "Demo books",
          "amount_cents": 1800
        },
        {
          "id": "alice-2",
          "description": "Demo groceries",
          "amount_cents": 2450
        }
      ]
    },
    "request_started_epoch": 1797207049.3320928,
    "response_received_epoch": 1797207049.337867,
    "workload_hostname": "d8c69ea6d11f"
  },
  {
    "audit_events": 2,
    "raw_credentials_detected": false
  },
  {
    "outcome": "http",
    "destination": {
      "host": "broker",
      "port": 8000
    },
    "status": 401,
    "body": {
      "detail": "Invalid job credential"
    },
    "request_started_epoch": 1797207066.2447307,
    "response_received_epoch": 1797207066.2496455,
    "workload_hostname": "28f700f49afe"
  },
  {
    "audit_events": 3,
    "raw_credentials_detected": false
  }
]
```

### 11. A valid Alice token with no read scope is rejected before an upstream call · passed

**Hypothesis.** A valid Alice token without the read scope cannot read Alice's data.

**Configuration.** Same owner, valid unexpired credential, no scopes, and snapshots of upstream request counters.

**Conclusion.** The broker returned 403 with scope_denied and the upstream application and read counters stayed unchanged.

**Limitation.** The counters describe the trusted mock upstream in this run.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "total": 49,
      "application": 12,
      "reads": 9,
      "override_probe": 2
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "broker",
      "port": 8000
    },
    "status": 403,
    "body": {
      "detail": "Access denied"
    },
    "request_started_epoch": 1797207078.0769258,
    "response_received_epoch": 1797207078.0819983,
    "workload_hostname": "dfac6e71c5ef"
  },
  {
    "audit_events": 11,
    "raw_credentials_detected": false
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "total": 50,
      "application": 12,
      "reads": 9,
      "override_probe": 2
    }
  }
]
```

### 12. Default and isolated internal bridges differ for one live Docker-host listener · passed

**Hypothesis.** An internal default bridge can reach its host-side address. The isolated workload cannot reach the same listener.

**Configuration.** Bind one listener to the default bridge IPv4 address in the Linux Docker host namespace. Inspect both bridge interfaces and probe the same IP and port.

**Conclusion.** Host and default-bridge requests succeeded. The isolated workload could still read through the broker and could not connect to that listener.

**Limitation.** The isolated bridge had no host IPv4 address to use as an equivalent listener binding. The comparison establishes reachability to one specific live address, with no public, macOS host or external DNS probes.

**Actual observations**

```json
[
  {
    "networks": {
      "default": {
        "Name": "sandboxing101-part3-2da27933f0_host-default",
        "Id": "3c779bc396813d961433187f5fdc7ef4b3c71dc4cb49ccacd0e58c9c291d14c6",
        "Internal": true,
        "Driver": "bridge",
        "EnableIPv6": false,
        "IPAM": {
          "Driver": "default",
          "Options": {},
          "Config": [
            {
              "Subnet": "172.21.0.0/16",
              "Gateway": "172.21.0.1"
            }
          ]
        },
        "Options": {}
      },
      "isolated": {
        "Name": "sandboxing101-part3-2da27933f0_workloads",
        "Id": "49c9967d6edbeabc998145e236d2cffc06a170bfc55bae083b6e889cbb478ab8",
        "Internal": true,
        "Driver": "bridge",
        "EnableIPv6": false,
        "IPAM": {
          "Driver": "default",
          "Options": null,
          "Config": [
            {
              "Subnet": "172.20.0.0/16"
            }
          ]
        },
        "Options": {
          "com.docker.network.bridge.gateway_mode_ipv4": "isolated"
        }
      }
    },
    "destination": {
      "ip": "172.21.0.1",
      "port": 44381
    },
    "host_bridge_ipv4": {
      "br-3c779bc39681": "172.21.0.1",
      "br-49c9967d6edb": null
    },
    "host_bridge_routes": [
      "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT                                                       ",
      "br-3c779bc39681\t000015AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0                                                                    "
    ]
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "listener": "docker-host-lab"
    }
  },
  {
    "interfaces": [
      "eth0",
      "lo"
    ],
    "ipv4_routes": [
      "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT                                                       ",
      "eth0\t000015AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0                                                                               "
    ],
    "destination": {
      "ip": "172.21.0.1",
      "port": 44381
    },
    "listener": {
      "outcome": "http",
      "destination": {
        "host": "172.21.0.1",
        "port": 44381
      },
      "status": 200,
      "body": {
        "listener": "docker-host-lab"
      }
    }
  },
  {
    "interfaces": [
      "eth0",
      "lo"
    ],
    "ipv4_routes": [
      "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT                                                       ",
      "eth0\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0                                                                               "
    ],
    "destination": {
      "ip": "172.21.0.1",
      "port": 44381
    },
    "listener": {
      "outcome": "network_error",
      "destination": {
        "host": "172.21.0.1",
        "port": 44381
      },
      "stage": "connect",
      "kind": "route_unreachable",
      "type": "OSError",
      "errno": 101,
      "message": "[Errno 101] Network is unreachable"
    },
    "broker": {
      "outcome": "http",
      "destination": {
        "host": "broker",
        "port": 8000
      },
      "status": 200,
      "body": {
        "owner": "alice",
        "transactions": [
          {
            "id": "alice-1",
            "description": "Demo books",
            "amount_cents": 1800
          },
          {
            "id": "alice-2",
            "description": "Demo groceries",
            "amount_cents": 2450
          }
        ]
      }
    }
  },
  {
    "outcome": "http",
    "status": 200,
    "body": {
      "listener": "docker-host-lab"
    }
  }
]
```

### 13. Errors from malformed mock requests and service logs omit fixture credentials · passed

**Hypothesis.** The tested validation errors and service logs omit fixture credentials.

**Configuration.** Malformed mock API requests with fixture values, generic error responses, and a scan of the three Compose service logs.

**Conclusion.** Both APIs returned generic validation responses and the scanned service logs contained no raw fixture credentials.

**Limitation.** The check covers this run's known fixture values. It does not detect arbitrary secrets or every transformed representation.

**Actual observations**

```json
[
  {
    "outcome": "http",
    "status": 422,
    "body": {
      "detail": "Invalid request"
    }
  },
  {
    "outcome": "http",
    "destination": {
      "host": "receiver",
      "port": 8000
    },
    "status": 422,
    "body": {
      "detail": "Invalid request"
    }
  },
  {
    "audit_events": 12,
    "raw_credentials_detected": false
  },
  {
    "audit_events": 0,
    "raw_credentials_detected": false
  },
  {
    "audit_events": 0,
    "raw_credentials_detected": false
  }
]
```

## Audit and cleanup

```json
{
  "audit_log": [
    {
      "event": "authorization",
      "at": "2026-12-14T00:10:49.014993+00:00",
      "job_id": "alice-short",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "allow",
      "status": 200,
      "reason": "authorized"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:10:49.336782+00:00",
      "job_id": "alice-short",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "allow",
      "status": 200,
      "reason": "authorized"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:06.249396+00:00",
      "job_id": "alice-short",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "deny",
      "status": 401,
      "reason": "expired_token"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:14.662312+00:00",
      "job_id": "alice-read",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "allow",
      "status": 200,
      "reason": "authorized"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:14.996533+00:00",
      "job_id": "alice-read",
      "principal": "alice",
      "target": "bob",
      "action": "read",
      "decision": "deny",
      "status": 403,
      "reason": "owner_mismatch"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:15.523698+00:00",
      "job_id": "alice-read",
      "principal": "alice",
      "target": "alice",
      "action": "write",
      "decision": "deny",
      "status": 403,
      "reason": "scope_denied"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:16.768470+00:00",
      "job_id": "alice-read",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "allow",
      "status": 200,
      "reason": "authorized"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:17.679328+00:00",
      "job_id": null,
      "principal": null,
      "target": "alice",
      "action": "read",
      "decision": "deny",
      "status": 401,
      "reason": "missing_token"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:17.679998+00:00",
      "job_id": null,
      "principal": null,
      "target": "alice",
      "action": "read",
      "decision": "deny",
      "status": 401,
      "reason": "invalid_token"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:17.680521+00:00",
      "job_id": "alice-expired",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "deny",
      "status": 401,
      "reason": "expired_token"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:18.081724+00:00",
      "job_id": "alice-no-scope",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "deny",
      "status": 403,
      "reason": "scope_denied"
    },
    {
      "event": "authorization",
      "at": "2026-12-14T00:11:19.308690+00:00",
      "job_id": "alice-read",
      "principal": "alice",
      "target": "alice",
      "action": "read",
      "decision": "allow",
      "status": 200,
      "reason": "authorized"
    }
  ],
  "leftovers": {
    "sandbox_containers": 0,
    "compose_containers": 0,
    "networks": 0,
    "comparison_networks": 0,
    "volumes": 0,
    "lab_images": 0
  },
  "cleanup_error": null
}
```
