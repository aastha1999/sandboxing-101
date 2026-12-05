# Docker sandbox experiments

The example workload for Part 2 is an agent that runs Python to total a CSV. The experiments below show what the environment can see, how much it can consume, and which permissions the executor can set before running that workload. The original CLI outputs were observed in Google Cloud Shell with Docker Engine `29.10.1` on `linux/amd64` and the `python:3.14-slim` image. The image index digest reported by both Cloud Shell and the local Colima engine was `sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604`. [Quick start](../README.md#quick-start)

Read each command as `docker run [options] [image] [program]`. The options set the container policy. The program after the image is what Docker runs inside the container. In these checks, `cat` prints a kernel setting and `grep` selects a line from the process status. In the finished executor, the submitted Python program takes that place.

## File visibility

Check whether Python can see a temporary file created in Cloud Shell when Docker receives only its path as a Python argument.

```sh
marker=$(mktemp /tmp/sandboxing-101.XXXXXX)
test -f "$marker" && echo 'Cloud Shell sees the file'
docker run --rm python:3.14-slim python -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).is_file())' "$marker"
rm -- "$marker"
```

**Expected and observed** — The shell printed `Cloud Shell sees the file`. Python printed `False` inside the container. The process resolves the filename in the container's own filesystem view, established using a Linux mount namespace.

## Network interfaces

Check which network interfaces the default container and the restricted container can see.

```sh
docker run --rm python:3.14-slim python -c 'import socket; print(socket.if_nameindex())'
docker run --rm --network none python:3.14-slim python -c 'import socket; print(socket.if_nameindex())'
```

**Expected** — The default run shows loopback and a network interface such as `eth0`. The restricted run shows only loopback.

**Observed** — `[(1, 'lo'), (2, 'eth0')]`, then `[(1, 'lo')]`. The Docker `none` driver sets up only the loopback interface in the container's network namespace. This check measured the interface list.

## CPU, memory, and process budgets

Read the limits Linux exposes through cgroup v2. The commands alternate between the default and restricted setting for each control.

```sh
docker run --rm python:3.14-slim cat /sys/fs/cgroup/cpu.max
docker run --rm --cpus=0.5 python:3.14-slim cat /sys/fs/cgroup/cpu.max

docker run --rm python:3.14-slim cat /sys/fs/cgroup/memory.max
docker run --rm --memory=128m python:3.14-slim cat /sys/fs/cgroup/memory.max

docker run --rm python:3.14-slim cat /sys/fs/cgroup/pids.max
docker run --rm --pids-limit=32 python:3.14-slim cat /sys/fs/cgroup/pids.max
```

| Setting | Expected with the flag | Observed default | Observed restricted | What Linux enforces |
| --- | --- | --- | --- | --- |
| CPU quota | 50 ms of CPU time per 100 ms | `max 100000` | `50000 100000` | A CPU-time budget shared by the container's processes |
| Memory | 128 MiB in bytes | `max` | `134217728` | A memory cap shared by the container's processes |
| Task count | 32 slots | `max` | `32` | A combined maximum for processes and threads |

These reads verified the configured values. A `max` at the container's cgroup means that group sets no limit of its own. Parent cgroups can impose limits too.

## Capabilities and user identity

Read the process's effective capabilities and user ID under separate Docker settings.

```sh
docker run --rm python:3.14-slim grep '^CapEff:' /proc/self/status
docker run --rm --cap-drop=ALL python:3.14-slim grep '^CapEff:' /proc/self/status

docker run --rm python:3.14-slim id -u
docker run --rm --user 1000:1000 python:3.14-slim id -u
```

| Check | Expected with the flag | Observed default | Observed restricted | Why |
| --- | --- | --- | --- | --- |
| Effective capabilities | All zeros | `00000000a80425fb` | `0000000000000000` | `--cap-drop=ALL` removed the administrative capabilities from the starting process. |
| Effective user ID | `1000` | `0` | `1000` | `--user` changed the process identity used in Linux permission checks. |

## Read-only filesystem and scratch space

Try the same write with the same image and user. Change which filesystem backs `/tmp`.

```sh
docker run --rm python:3.14-slim sh -c 'touch /tmp/sandboxing-101.txt && echo "write succeeded"'
docker run --rm --read-only python:3.14-slim sh -c 'touch /tmp/sandboxing-101.txt && echo "write succeeded"'
docker run --rm --read-only --tmpfs /tmp:rw,size=32m python:3.14-slim sh -c 'touch /tmp/sandboxing-101.txt && echo "write succeeded"'
```

**Expected** — Success, then a read-only error, then success.

**Observed**

```text
write succeeded
touch: cannot touch '/tmp/sandboxing-101.txt': Read-only file system
write succeeded
```

**Why** — The second run made the root filesystem read-only, including the ordinary `/tmp` directory. In the third run, Linux resolved `/tmp` on a separate writable tmpfs mount.

## System calls and new privileges

Read Linux process status to check seccomp filter mode and the no-new-privileges setting.

```sh
docker run --rm python:3.14-slim grep '^Seccomp:' /proc/self/status

docker run --rm python:3.14-slim grep '^NoNewPrivs:' /proc/self/status
docker run --rm --security-opt no-new-privileges=true python:3.14-slim grep '^NoNewPrivs:' /proc/self/status
```

**Expected and observed** — The default container reported `Seccomp: 2`, which means syscall filtering was active. `NoNewPrivs` was `0` by default and `1` with the flag. Linux uses the enabled flag to prevent a process from gaining additional privileges from an executable file when it starts another program. These checks read the process's reported settings.

## Run a CSV job with the controls together

Run a Python job that creates a two-row sample CSV in `/tmp`, reads it, and prints the sum. The Docker options above the image name apply the policy. `-i` keeps standard input open, and `python -` runs the source that Bash sends between the `PY` markers. The `mode=1777` setting gives the non-root process a writable `/tmp`. Docker applies its default seccomp profile.

```sh
docker run --rm -i \
  --network none \
  --cpus=0.5 --memory=128m --pids-limit=32 \
  --cap-drop=ALL --user 1000:1000 \
  --read-only --tmpfs /tmp:rw,size=32m,mode=1777 \
  --security-opt no-new-privileges=true \
  python:3.14-slim python - <<'PY'
import csv
from pathlib import Path

path = Path("/tmp/sales.csv")
path.write_text("item,amount\nKeyboard,25\nMouse,15\n")

with path.open() as sales:
    total = sum(int(row["amount"]) for row in csv.DictReader(sales))

print(f"Total sales: ${total}")
PY
```

**Expected** — `Total sales: $40`. The command should be able to create and read the small CSV on its writable tmpfs while using the restricted policy. Docker sends the Python result back to the terminal and removes the container at exit.

**Observed in Google Cloud Shell**

```text
Total sales: $40
```

**Why** — The policy gave the non-root Python process a writable tmpfs at `/tmp`. Python created and read `sales.csv` there, added the two amounts, and returned the total through stdout. This run demonstrates that the sample workload works with the controls enabled together. The individual checks above record the observed behavior and kernel-reported settings for each control.

## Terminal screenshots

These screenshots show the same CSV job rerun locally on Colima.

**Restricted Docker run.** The container runs the CSV program with the restrictions above and prints `Total sales: $40`.

![Terminal screenshot of the restricted Docker command and Python CSV program printing Total sales: $40.](screenshots/restricted-docker-csv.png)

**Live API run.** `csv-job.json` contains the CSV program above as the `code` field. The local `POST /execute` request returns HTTP `200`, exit code `0`, and `Total sales: $40` in `stdout`. See the [local API instructions](../ARCHITECTURE.md#run-locally).

![Terminal screenshot of curl calling the local execute endpoint and receiving HTTP 200, exit code 0, and Total sales: $40 in stdout.](screenshots/live-api-csv.png)
