"""Prepare a sandbox for a trusted Part 3 experiment."""

from uuid import uuid4

from docker.errors import DockerException, NotFound
from docker.types import LogConfig
from requests.exceptions import RequestException

from executor import ExecutionResult, PYTHON_IMAGE, SandboxExecutionError, _run_and_capture


def execute_workload(client, code: str, *, network: str | None,
                     environment: dict[str, str] | None, labels: dict[str, str]) -> ExecutionResult:
    """Run a lab fixture with the Part 2 limits and a runner-selected network."""
    network_options = {"network_mode": "none"} if network is None else {"network": network}
    # Name the job before creation so cleanup can resolve an ambiguous request.
    name = f"sandboxing-101-{uuid4().hex}"
    try:
        container = client.containers.create(
            image=PYTHON_IMAGE,
            command=["python", "-I", "-B", "-u", "-c", code],
            name=name,
            **network_options,
            environment=environment,
            labels=labels,
            nano_cpus=500_000_000,
            mem_limit="128m",
            pids_limit=32,
            cap_drop=["ALL"],
            user="1000:1000",
            read_only=True,
            tmpfs={"/tmp": "rw,size=32m,mode=1777"},
            security_opt=["no-new-privileges=true", "seccomp=builtin"],
            log_config=LogConfig(type=LogConfig.types.NONE),
        )
        return _run_and_capture(container)
    finally:
        try:
            client.api.remove_container(name, force=True, v=True)
        except NotFound:
            pass
        except (DockerException, RequestException) as error:
            raise SandboxExecutionError(f"Docker could not confirm cleanup of {name}.") from error
