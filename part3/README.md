# Sandboxing 101 Part 3

How can code in a sandbox call an authenticated API while the upstream key stays outside the workload? This lab compares four configurations with the same Docker execution limits and synthetic transactions for Alice and Bob. The broker gives Alice’s job a scoped way to read her transactions. Its job token is itself a credential.

## Run the lab

From this directory, run the suite with Python 3.11 or newer, Docker Compose v2 or newer, and a local Linux Docker Engine that supports cgroup v2, seccomp, internal bridge `isolated` gateway mode, and a host network namespace.

```sh
make experiment
```

On a Mac using the Colima profile from the [root README](../README.md), select the same engine for Docker Compose and the Python SDK:

```sh
colima start sandboxing-101 --activate=false
export DOCKER_HOST="unix://$HOME/.colima/sandboxing-101/docker.sock"
make experiment
```

From the repository root, the equivalent command is `make -C part3 experiment`. The first run may download Python dependencies and the public base image. Experiment traffic stays on the local engine. The harness waits for Compose health checks, runs the tests, and removes the project label's containers, networks, and lab image. The base image can be reused. The harness uses the selected engine and leaves the Colima profile lifecycle to the operator.

The command replaces [RESULTS.md](RESULTS.md) and [results.json](results.json) with observations from the latest run. Results identify the engine and Compose versions, show how each hypothesis was tested, and include actual commands, HTTP responses, socket errors, routes, broker decisions, and cleanup counts. Evidence is sanitized recursively, and both rendered files are checked for every generated raw fixture value before being written. The suite exits nonzero on setup, test, or cleanup failure, including an unverified check. An engine without isolated mode cannot verify the hardened setup.

## Architecture

```mermaid
flowchart LR
    Driver[Trusted host runner] -->|Docker Engine API| Job
    Driver -->|Configure token hashes and job metadata| Broker
    Driver -->|Local control requests via Docker exec| Upstream
    Driver -->|Read receipts via Docker exec| Receiver
    subgraph Workloads[Internal IPv4 bridge with isolated gateway mode]
        Job[Untrusted Python workload] -->|Scoped bearer token| Broker
        Broker[Trusted FastAPI broker]
    end
    subgraph UpstreamNet[Internal upstream network]
        Upstream[Synthetic transactions API]
    end
    Broker -->|Fixed endpoint and dummy upstream key| Upstream
    subgraph Demo[Separate internal demo network]
        Receiver[Controlled mock receiver]
    end
```

The broker joins `workloads` and `upstream`. The receiver uses a separate `demo` bridge. The deliberately exposed demo workload joins `demo`, and the disconnected workload uses Docker’s `none` driver. Compose publishes no ports. [Docker Compose networking](https://docs.docker.com/compose/how-tos/networking/) · [Docker `none` driver](https://docs.docker.com/engine/network/drivers/none/)

```mermaid
flowchart LR
    subgraph Default[Temporary internal bridge with default gateway mode]
        DefaultJob[Default-bridge workload]
    end
    subgraph Isolated[Internal workloads bridge with isolated gateway mode]
        Hardened[Hardened workload] --> Broker[Broker]
    end
    subgraph Host[Linux Docker host namespace]
        Probe[HTTP listener bound to the default bridge IPv4 and an ephemeral port]
        Control[Host positive control] --> Probe
    end
    DefaultJob -->|Probe the live address| Probe
    Hardened -.->|Probe the same IPv4 and port| Probe
```

The comparison measures one live listener from the host and from both workload networks. A trusted helper uses the Linux engine’s host network namespace and binds only the temporary default bridge address. The isolated bridge has no host IPv4 address, so both workloads probe the existing listener on the default bridge. The test records the bridge interfaces, network inspection, routes, and exact connection outcome. Docker documents the gateway behavior. The local experiment measures one destination and uses no public hosts or external DNS targets. [Docker bridge gateway modes](https://docs.docker.com/engine/network/port-publishing/#gateway-modes)

```mermaid
sequenceDiagram
    participant Job as Alice's workload
    participant Broker as Trusted broker
    participant API as Transactions API
    Job->>Broker: GET /transactions/alice with job bearer token
    Broker->>Broker: Hash lookup, expiry, owner and scope checks
    alt Alice reads her transactions
        Broker->>API: GET /transactions/alice with upstream key
        API-->>Broker: Alice's synthetic transactions
        Broker-->>Job: 200 and Alice's transactions
    else Wrong owner, missing read scope, or attempted write
        Broker-->>Job: 403
    else Missing, invalid or expired token
        Broker-->>Job: 401
    end
```

## What the experiments check

| # | Experiment | Evidence |
| --- | --- | --- |
| 1 | Credential visibility | The job hashes the dummy key it reads from its environment. The harness checks that it matches the injected key. |
| 2 | Isolation with a reachable receiver | A separate job sends the dummy key to the lab receiver. A trusted receiver-side check observes the matching fingerprint. |
| 3 | Docker `none` | A workload tries both mock addresses by IPv4. Authorized workloads check the same IPs and ports before and after. |
| 4 | External credential storage | The hardened job checks environment variables, Docker-mounted regular files outside the kernel pseudofilesystems, and expected secret paths. It also checks the Part 2 runtime restrictions. |
| 5 | Authorized read and fixed destination | Alice gets two transactions totaling 4,250 cents while supplying a conflicting owner and URL. A reachable, instrumented endpoint counts zero extra override requests. |
| 6 | Cross-user read | Alice’s token requests Bob’s path and supplies Alice as a query parameter. The test checks the denial body and the broker’s audit reason. |
| 7 | Unauthorized write | Alice’s token attempts a change. The test reads Alice’s upstream state before and after, then verifies the mock write endpoint using the trusted key on Bob’s separate fixture. |
| 8 | Direct mock-service access | Bracket direct-IP failures with successful checks to the exact IPs and ports from allowed networks. Check DNS separately and read Alice’s transactions through the broker in the same hardened workload. |
| 9 | Invalid credentials and audit | Missing, unknown, and already-expired credentials yield generic `401` responses with distinct audit reasons. |
| 10 | Live expiry and bearer reuse | Run this check first. Use a short token in two distinct workloads before its recorded deadline, then use that same token after the deadline. Compare broker timestamps and HTTP responses. |
| 11 | Same owner, missing scope | Alice’s valid token with no scopes gets `403` and `scope_denied`. Upstream counters detect forwarding attempts even if an upstream handler would reject them. |
| 12 | Docker host reachability | Compare the default and isolated gateways using one live listener on the Linux engine host. The isolated workload also calls the broker. |
| 13 | Validation and credential handling | Malformed mock requests return generic errors. Service logs and the two rendered artifacts are checked against the generated fixture values. |

An HTTP `401` or `403` records an application rejection. DNS resolution, routing errors, and timeouts are captured separately. Connection refusal or timeout is inconclusive in the direct-IP isolation checks. Audit `allow` entries describe the broker’s decision before forwarding. HTTP responses show whether the operation succeeded. The [threat model](SECURITY.md) describes what each boundary covers.

## Code map

- `services.py` contains the upstream API, receiver, and broker. `control.py` makes trusted, local API checks inside the relevant Compose service.
- `workloads.py` contains the short programs run inside the sandbox. `test_experiments.py` holds the assertions. `run_experiments.py` provisions the fixtures, selects the networks, and records evidence.
- `host_listener.py` runs the temporary Docker-host HTTP listener and reports the two lab bridge addresses and routes.
- `sandbox.py` applies the Part 2 container limits with a network and fixture variables selected by the trusted Part 3 runner. It reuses deadlines and bounded output capture from the [Part 2 executor](../executor.py). The Part 2 `execute(code)` entry point still selects the `none` network.
