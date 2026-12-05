# Sandbox execution architecture

An agent or local script sends Python source to `POST /execute`. FastAPI checks the request and passes the source to the executor. The executor creates a fresh Docker container, applies the policy, runs the code, collects its output, and removes the container.

```mermaid
flowchart LR
    Caller[Local caller] -->|Python source| API[FastAPI]
    API -->|Validated source| Executor[Python executor]
    Executor -->|Create, attach, start, wait, remove| Docker[Docker Engine in Colima]
    Docker -->|Fixed policy| Container[Python job container]
    Container -->|Output and exit status| Docker
    Docker --> Executor
    Executor -->|Execution result| API
    API -->|JSON| Caller
```

## API contract

`POST /execute` accepts a JSON object with one field, `code`. FastAPI caps the HTTP body at 512 KiB, and the executor caps the decoded UTF-8 Python source at 64 KiB. The service chooses the Docker policy for each run.

| HTTP status | Meaning |
| --- | --- |
| `200` | Execution produced a result. Check `exit_code`, `timed_out`, and the per-stream truncation fields. A timeout has `exit_code: null`. |
| `413` | The request body exceeded 512 KiB. |
| `422` | The request shape or Python source failed validation. |
| `503` | The executor encountered a Docker or cleanup error. The API returns a generic message and records the failure in its local log. |

## Execution policy and lifecycle

The [executor](executor.py) uses `python:3.14-slim`, disables external container networking, and caps CPU at half a CPU, memory at 128 MiB, and tasks at 32. Python starts as user and group `1000`, with capabilities dropped, Docker's built-in seccomp profile, and `no-new-privileges`. The root filesystem is read-only, and `/tmp` is a writable 32 MiB tmpfs. The executor passes the code directly to Python as an argument. The Docker socket and host directories stay outside the job container.

FastAPI runs the synchronous route in a worker thread, so the blocking SDK calls can wait for Docker while the HTTP server continues handling requests. The executor attaches to both output streams before starting the container and keeps up to 64 KiB of raw data per stream. It requests termination after the five-second workload deadline. Container startup, output collection, and removal also take time, so the HTTP response may take longer. The `finally` block requests container removal and surfaces cleanup errors. [FastAPI on blocking calls](https://fastapi.tiangolo.com/async/#path-operation-functions)

## Run locally

With the project dependencies installed, the Python image pulled, and the dedicated Colima profile running, start the service on loopback:

```sh
DOCKER_HOST="unix://$HOME/.colima/sandboxing-101/docker.sock" \
  .venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

From a second terminal:

```sh
curl --fail-with-body http://127.0.0.1:8000/execute \
  -H 'Content-Type: application/json' \
  -d '{"code":"print(40)"}'
```

Use `requirements.txt` for the service. Install `requirements-dev.txt` to run the tests with `.venv/bin/python -m unittest discover -s tests -v`. The [experiment notes](experiments/README.md) show what the Docker controls do individually.
