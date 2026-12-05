"""Local HTTP interface for the Python sandbox."""

import logging

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from executor import (
    MAX_SOURCE_BYTES,
    ExecutionResult,
    InvalidSourceError,
    SandboxExecutionError,
    execute,
)


MAX_REQUEST_BYTES = 512 * 1024
logger = logging.getLogger(__name__)
app = FastAPI(title="Sandboxing 101", max_body_size=MAX_REQUEST_BYTES)


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: str = Field(max_length=MAX_SOURCE_BYTES)


@app.post(
    "/execute",
    responses={
        413: {"description": "Request body exceeds 512 KiB"},
        503: {"description": "Sandbox execution failed"},
    },
)
def execute_python(request: ExecuteRequest) -> ExecutionResult:
    """Run Python source under the service's fixed Docker policy."""
    try:
        return execute(request.code)
    except InvalidSourceError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except SandboxExecutionError as error:
        logger.warning("Sandbox execution failed: %s", error)
        raise HTTPException(
            status_code=503, detail="The sandbox could not complete the execution."
        ) from error
