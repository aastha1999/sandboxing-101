import unittest
from unittest.mock import Mock

from requests.exceptions import ConnectionError, ReadTimeout
from urllib3.exceptions import ReadTimeoutError

from executor import _start_and_wait


class ExecutorTimeoutTests(unittest.TestCase):
    def test_read_timeout_stops_the_container(self):
        for error in (
            ReadTimeout("Timed out before receiving headers"),
            ConnectionError(ReadTimeoutError(None, None, "Timed out reading body")),
        ):
            with self.subTest(error=error):
                container = Mock()
                container.wait.side_effect = error

                self.assertIsNone(_start_and_wait(container))

                container.kill.assert_called_once_with()

    def test_connection_failure_remains_an_error(self):
        container = Mock()
        container.wait.side_effect = ConnectionError("Engine connection refused")

        with self.assertRaises(ConnectionError):
            _start_and_wait(container)

        container.kill.assert_not_called()
