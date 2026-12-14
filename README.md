# Sandboxing 101

A local Python execution sandbox for **Sandboxing 101: Building a Sandbox for AI Agents**. Send Python source to `POST /execute`. The service runs it in a fresh Docker container with a fixed policy and returns the output, exit status, and timeout information. The walkthrough follows an agent that totals a small CSV.

## Part 3 · Credential brokering

Part 3 lets sandboxed Python read from a mock transactions API through a broker. The upstream API key stays in trusted services, and the workload receives a short-lived bearer token scoped to its own transactions. Thirteen local experiments cover credential visibility, authorization, token expiry, and Docker network reachability.

[Implementation and quick start](part3/README.md) · [Broker source](part3/services.py) · [Experiment results](part3/RESULTS.md) · [Threat model](part3/SECURITY.md)

## Quick start

Use Python 3.11 or newer on the host and a reachable Linux Docker Engine with cgroups and seccomp support. The local setup was verified on Apple Silicon with Colima and Docker Engine `29.5.2`.

### 1. Select a Docker engine

On Linux, use your running Docker engine. On an Apple Silicon Mac, you can start a dedicated Colima profile. Install Colima and the Docker CLI through Homebrew if you need them:

```sh
HOMEBREW_NO_INSTALL_CLEANUP=1 brew install colima docker
```

Start and select the project profile in your shell:

```sh
colima start sandboxing-101 --vm-type vz --runtime docker --activate=false --mount none --disk 20
export DOCKER_HOST="unix://$HOME/.colima/sandboxing-101/docker.sock"
```

### 2. Install dependencies and start the API

Run these from the repository root in the same shell:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c 'import docker; client = docker.from_env(); client.images.pull("python:3.14-slim"); client.close()'
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

### 3. Send a Python job

Run this from a second terminal:

```sh
curl --fail-with-body http://127.0.0.1:8000/execute \
  -H 'Content-Type: application/json' \
  -d '{"code":"print(40)"}'
```

```json
{
  "exit_code": 0,
  "timed_out": false,
  "stdout": "40\n",
  "stderr": "",
  "stdout_truncated": false,
  "stderr_truncated": false
}
```

Open `http://127.0.0.1:8000/docs` for the interactive API schema. HTTP `200` carries an execution result, including nonzero exits and timeouts. Invalid input returns `422`, oversized requests return `413`, and a Docker service or cleanup failure returns `503`. The [architecture notes](ARCHITECTURE.md) describe the request flow and response fields.

## Architecture

```mermaid
flowchart LR
    Caller[Local caller] -->|Python source| API[FastAPI]
    API --> Executor[Python executor]
    Executor -->|Create, attach, start, wait, remove| Engine[Docker Engine]
    Engine --> Job[Fresh Python container]
    Job -->|Output and exit status| Engine
    Engine --> Executor
    Executor -->|Execution result| API
    API -->|JSON| Caller
```

[`app.py`](app.py) validates the request. [`executor.py`](executor.py) owns container configuration and cleanup. The Docker socket stays with the trusted executor. Each job receives Python source as an argument to `python -c` and gets a fresh container with a read-only root filesystem and writable scratch space.

## What the experiments showed

The individual CLI checks ran in Google Cloud Shell on `linux/amd64` with Docker Engine `29.10.1`. The SDK and API checks ran locally on Colima on `linux/arm64` with Docker Engine `29.5.2`. Both used `python:3.14-slim`. The [experiment commands and observations](experiments/README.md) record expected and actual results for each control. The [terminal screenshots](experiments/README.md#terminal-screenshots) show the restricted Docker run and API response on Colima.

| Check | Observed result |
| --- | --- |
| Filesystem visibility | Cloud Shell saw its temporary marker. Python inside the container reported `False` for that path. |
| Network isolation | The default container showed `lo` and `eth0`. The restricted container showed only `lo`. |
| Resource settings | Linux reported `50000 100000` for CPU, `134217728` bytes for memory, and `32` tasks with the corresponding limits applied. |
| User and capabilities | The configured user ID was `1000`, and dropping capabilities cleared the effective capability set. |
| Read-only root and tmpfs | The same write succeeded by default, failed with `Read-only file system`, and succeeded again with a writable tmpfs at `/tmp`. |
| Seccomp and new privileges | Linux reported `Seccomp: 2` and `NoNewPrivs: 1` inside the restricted SDK job. |
| CSV job over HTTP | The live API returned HTTP `200`, exit code `0`, and `Total sales: $40` on stdout. |
| Output capture | An output-heavy job retained 65,536 bytes on each stream and reported truncation for both. |
| Deadline and cleanup | A sleeping job timed out, returned its earlier stdout, and left no workload container behind after the checks. |

## Design decisions

- **The executor chooses the policy.** Callers provide only Python source. The executor sets networking, CPU, memory, task count, user identity, capabilities, seccomp, and filesystem rules.
- **The API and execution limits are separate.** The request body is capped at 512 KiB, Python source at 64 KiB, and captured stdout and stderr at 64 KiB each before decoding. The executor reads output as the job runs and reports truncation per stream.
- **The deadline sits outside the job.** The executor starts a five-second workload deadline and asks Docker to kill an overrun. Startup, output collection, and cleanup also contribute to HTTP response time.
- **Scratch state is temporary.** `/tmp` is a 32 MiB tmpfs. The executor uses live output capture and disables Docker's persistent log driver for workload containers.

## Security limits

This is an educational, single-developer prototype. Keep the HTTP listener on loopback and use harmless inputs. Ordinary Docker containers share the Linux kernel that enforces their restrictions. A service for hostile multi-tenant code would need a stronger isolation boundary, authentication, per-tenant quotas, and limits on aggregate resource use.

The executor has privileged access to Docker. The workload receives its source and container filesystem. Keep credentials and sensitive mounts outside workload containers. Cleanup runs in a `finally` block and reports Docker errors. Abrupt termination of the executor or loss of the engine connection can leave a container for the operator to remove.

## Tests

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
```

The automated tests cover request validation, response fields, Docker error handling, and the timeout path.
