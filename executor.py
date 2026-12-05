"""Run one Python job under the Docker policy used in the CSV experiment."""

from contextlib import closing, suppress
from dataclasses import asdict, dataclass, field
import json
import sys
from threading import Thread
from time import monotonic
from uuid import uuid4

import docker
from docker.errors import APIError, DockerException, ImageNotFound, NotFound
from docker.types import LogConfig
from requests.exceptions import ConnectionError, ReadTimeout, RequestException
from urllib3.exceptions import ReadTimeoutError


PYTHON_IMAGE = "python:3.14-slim"
EXECUTION_TIMEOUT_SECONDS = 5
DOCKER_REQUEST_TIMEOUT_SECONDS = 5
OUTPUT_DRAIN_TIMEOUT_SECONDS = 2
MAX_SOURCE_BYTES = 64 * 1024
MAX_OUTPUT_BYTES = 64 * 1024


class SandboxExecutionError(RuntimeError):
    """The executor could not complete a Docker operation."""


class InvalidSourceError(ValueError):
    """The input cannot be passed to Python as source code."""


@dataclass(frozen=True)
class ExecutionResult:
    exit_code: int | None
    timed_out: bool
    stdout: str
    stderr: str
    stdout_truncated: bool
    stderr_truncated: bool


@dataclass
class _BoundedOutput:
    data: bytearray = field(default_factory=bytearray)
    truncated: bool = False

    def append(self, chunk: bytes | None) -> None:
        if not chunk:
            return
        available = MAX_OUTPUT_BYTES - len(self.data)
        self.data.extend(chunk[:available])
        if len(chunk) > available:
            self.truncated = True


def execute(code: str) -> ExecutionResult:
    """Run source code in a fresh container and return its bounded output."""
    if not isinstance(code, str):
        raise TypeError("Python source must be a string.")
    if "\0" in code:
        raise InvalidSourceError("Python source must not contain a NUL character.")
    try:
        source_size = len(code.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise InvalidSourceError("Python source must be valid UTF-8.") from error
    if source_size > MAX_SOURCE_BYTES:
        raise InvalidSourceError(f"Python source is limited to {MAX_SOURCE_BYTES} bytes.")

    try:
        with closing(docker.from_env(timeout=DOCKER_REQUEST_TIMEOUT_SECONDS)) as client:
            return _execute_with_client(client, code)
    except ImageNotFound as error:
        raise SandboxExecutionError(
            f"The Python image is missing. Run `docker pull {PYTHON_IMAGE}`."
        ) from error
    except (DockerException, RequestException) as error:
        raise SandboxExecutionError("Docker could not complete the execution.") from error


def _execute_with_client(client, code: str) -> ExecutionResult:
    # Choose the name before creation so cleanup can locate an ambiguous request.
    name = f"sandboxing-101-{uuid4().hex}"
    try:
        container = client.containers.create(
            image=PYTHON_IMAGE,
            command=["python", "-I", "-B", "-u", "-c", code],
            name=name,
            network_mode="none",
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
            raise SandboxExecutionError(
                f"Docker could not confirm cleanup of {name}."
            ) from error


def _run_and_capture(container) -> ExecutionResult:
    stdout = _BoundedOutput()
    stderr = _BoundedOutput()
    output_errors: list[Exception] = []

    # Attach before starting so even a very short job has its output captured.
    stream = container.attach(stdout=True, stderr=True, stream=True, demux=True)

    def read_output() -> None:
        try:
            for out, err in stream:
                stdout.append(out)
                stderr.append(err)
        except Exception as error:
            output_errors.append(error)

    reader = Thread(target=read_output, daemon=True)
    try:
        reader.start()
        exit_code = _start_and_wait(container)
        reader.join(OUTPUT_DRAIN_TIMEOUT_SECONDS)
        if reader.is_alive():
            raise SandboxExecutionError("The Docker output stream did not close.")
        if output_errors:
            raise SandboxExecutionError("Docker output could not be read.") from output_errors[0]
        return ExecutionResult(
            exit_code=exit_code,
            timed_out=exit_code is None,
            stdout=stdout.data.decode("utf-8", errors="replace"),
            stderr=stderr.data.decode("utf-8", errors="replace"),
            stdout_truncated=stdout.truncated,
            stderr_truncated=stderr.truncated,
        )
    finally:
        with suppress(OSError):
            stream.close()
        if reader.is_alive():
            reader.join(OUTPUT_DRAIN_TIMEOUT_SECONDS)


def _start_and_wait(container) -> int | None:
    deadline = monotonic() + EXECUTION_TIMEOUT_SECONDS
    try:
        container.start()
        remaining = deadline - monotonic()
        if remaining > 0:
            status = container.wait(timeout=remaining)
            if status.get("Error") or not isinstance(status.get("StatusCode"), int):
                raise SandboxExecutionError("Docker did not report a valid exit status.")
            return status["StatusCode"]
    except (ReadTimeout, ConnectionError) as error:
        # Requests wraps a read timeout in ConnectionError after headers arrive.
        if isinstance(error, ConnectionError) and not (
            error.args and isinstance(error.args[0], ReadTimeoutError)
        ):
            raise

    try:
        container.kill()
    except APIError as error:
        if error.status_code != 409:  # The container stopped as the deadline expired.
            raise
    return None


def main() -> int:
    """Read source from standard input and write the execution result as JSON."""
    try:
        source = sys.stdin.buffer.read(MAX_SOURCE_BYTES + 1)
        if len(source) > MAX_SOURCE_BYTES:
            raise ValueError(f"Python source is limited to {MAX_SOURCE_BYTES} bytes.")
        result = execute(source.decode("utf-8"))
    except (ValueError, SandboxExecutionError) as error:
        print(error, file=sys.stderr)
        return 1

    print(json.dumps(asdict(result)))
    return 124 if result.timed_out else (result.exit_code or 0)


if __name__ == "__main__":
    raise SystemExit(main())
