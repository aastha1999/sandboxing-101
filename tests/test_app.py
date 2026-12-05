import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import MAX_REQUEST_BYTES, app
from executor import ExecutionResult, MAX_SOURCE_BYTES, SandboxExecutionError


class ExecuteEndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_runs_source_and_returns_the_execution_result(self):
        result = ExecutionResult(0, False, "hello\n", "notice\n", False, True)
        with patch("app.execute", return_value=result) as run:
            response = self.client.post("/execute", json={"code": 'print("hello")'})

        run.assert_called_once_with('print("hello")')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "exit_code": 0,
            "timed_out": False,
            "stdout": "hello\n",
            "stderr": "notice\n",
            "stdout_truncated": False,
            "stderr_truncated": True,
        })

    def test_workload_failure_and_timeout_are_execution_results(self):
        for result in (
            ExecutionResult(7, False, "", "failed\n", False, False),
            ExecutionResult(None, True, "started\n", "", False, False),
        ):
            with self.subTest(result=result), patch("app.execute", return_value=result):
                response = self.client.post("/execute", json={"code": "pass"})

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["exit_code"], result.exit_code)
                self.assertEqual(response.json()["timed_out"], result.timed_out)
                self.assertEqual(response.json()["stdout"], result.stdout)

    def test_rejects_invalid_requests_and_policy_overrides(self):
        with patch("app.execute") as run:
            for payload in ({}, {"code": 7}, {"code": "pass", "network": "host"}):
                with self.subTest(payload=payload):
                    self.assertEqual(self.client.post("/execute", json=payload).status_code, 422)

        run.assert_not_called()

    def test_rejects_oversized_bodies_before_execution(self):
        with patch("app.execute") as run:
            response = self.client.post("/execute", json={"code": "x" * MAX_REQUEST_BYTES})

        self.assertEqual(response.status_code, 413)
        run.assert_not_called()

    def test_rejects_invalid_source_before_contacting_docker(self):
        with patch("executor.docker.from_env") as connect:
            for source, detail in (
                ("é" * (MAX_SOURCE_BYTES // 2 + 1), "Python source is limited to 65536 bytes."),
                ("\0", "Python source must not contain a NUL character."),
            ):
                response = self.client.post("/execute", json={"code": source})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {"detail": detail})

        connect.assert_not_called()

    def test_engine_failure_returns_generic_service_error(self):
        error = SandboxExecutionError("Docker could not confirm cleanup of test-container.")
        with patch("app.execute", side_effect=error), self.assertLogs("app", level="WARNING"):
            response = self.client.post("/execute", json={"code": "pass"})

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "The sandbox could not complete the execution."})
