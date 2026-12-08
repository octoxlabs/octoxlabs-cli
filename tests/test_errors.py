from __future__ import annotations

import socket
import ssl

import pytest
import requests
import urllib3
from octoxlabs import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    ConfigurationError,
    InvalidResponseError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    WaitTimeoutError,
)

from octoxlabs_cli.errors import SESSION_ONLY, CLIError, ExitCode, describe

POOL = urllib3.HTTPSConnectionPool("octox.test")


def chain(outer: Exception, inner: BaseException) -> Exception:
    """Make ``outer`` look raised from ``inner``, as ``raise outer from inner`` does."""
    outer.__cause__ = inner
    return outer


def api_error(error_class: type[APIError], status: int) -> APIError:
    return error_class("detail", status_code=status, method="GET", url="https://octox.test/api/x", body=None)


def test_cli_errors_keep_their_code_and_hint() -> None:
    failure = describe(CLIError("Bad", exit_code=ExitCode.NOT_FOUND, hint="Try again"))
    assert (failure.message, failure.exit_code, failure.hint) == ("Bad", ExitCode.NOT_FOUND, "Try again")


def test_cli_errors_default_to_a_generic_error() -> None:
    assert describe(CLIError("Bad")).exit_code is ExitCode.ERROR


def test_configuration_errors() -> None:
    failure = describe(ConfigurationError("Invalid Octox Labs URL 'x'"))
    assert failure.exit_code is ExitCode.CONFIGURATION
    assert failure.hint is not None
    assert "OCTOXLABS_URL" in failure.hint


@pytest.mark.parametrize(
    ("error_class", "status", "exit_code"),
    [
        (AuthenticationError, 401, ExitCode.AUTHENTICATION),
        (PermissionDeniedError, 403, ExitCode.PERMISSION_DENIED),
        (NotFoundError, 404, ExitCode.NOT_FOUND),
        (BadRequestError, 400, ExitCode.BAD_REQUEST),
        (RateLimitError, 429, ExitCode.RATE_LIMITED),
        (ServerError, 500, ExitCode.SERVER_ERROR),
        (APIError, 405, ExitCode.ERROR),
    ],
)
def test_api_errors(error_class: type[APIError], status: int, exit_code: ExitCode) -> None:
    failure = describe(api_error(error_class, status))
    assert failure.exit_code is exit_code
    assert failure.message == f"{status}: detail"


def test_permission_errors_point_at_the_role() -> None:
    hint = describe(api_error(PermissionDeniedError, 403)).hint
    assert hint is not None
    assert "role" in hint


def test_session_only_actions_point_at_the_web_interface() -> None:
    body = {"detail": "This action needs a browser session; API tokens cannot perform it.", "code": SESSION_ONLY}
    error = PermissionDeniedError("detail", status_code=403, method="POST", url="https://octox.test/api/x", body=body)

    failure = describe(error)

    assert failure.exit_code is ExitCode.PERMISSION_DENIED
    assert failure.message.startswith("This action needs a browser session")
    assert failure.hint == "Do it in the web interface."


def test_authentication_errors_point_at_the_token() -> None:
    hint = describe(api_error(AuthenticationError, 401)).hint
    assert hint is not None
    assert "OCTOXLABS_TOKEN" in hint


def test_wait_timeouts() -> None:
    failure = describe(WaitTimeoutError("Discovery 7 did not finish within 60 seconds", last=None))
    assert (failure.exit_code, failure.hint) == (ExitCode.WAIT_TIMEOUT, "The job goes on running on the server.")


def test_other_sdk_errors() -> None:
    failure = describe(InvalidResponseError("Not JSON"))
    assert (failure.message, failure.exit_code) == ("Not JSON", ExitCode.ERROR)


def test_other_exceptions_are_not_described() -> None:
    with pytest.raises(TypeError, match="Cannot describe ValueError"):
        describe(ValueError("bug"))


def test_timeout() -> None:
    failure = describe(APITimeoutError("GET timed out"), url="https://octox.test:8443")
    assert failure.message == "octox.test:8443 did not respond in time"
    assert failure.exit_code is ExitCode.CONNECTION
    assert failure.hint is not None
    assert "--timeout" in failure.hint


def test_untrusted_certificate() -> None:
    verification = ssl.SSLCertVerificationError(1, "certificate verify failed")
    verification.verify_message = "self-signed certificate"
    # The chain requests and urllib3 build when verification fails.
    retries = urllib3.exceptions.MaxRetryError(POOL, "/api/token/token", urllib3.exceptions.SSLError(verification))
    error = chain(APIConnectionError("TLS verification failed"), requests.exceptions.SSLError(retries))

    failure = describe(error, url="https://octox.test")

    assert failure.message == "Could not verify the TLS certificate of octox.test: self-signed certificate"
    assert failure.exit_code is ExitCode.CONNECTION
    assert failure.hint is not None
    assert "OCTOXLABS_VERIFY_SSL=false" in failure.hint
    assert "REQUESTS_CA_BUNDLE" in failure.hint


def test_unresolvable_host() -> None:
    error = chain(APIConnectionError("Could not reach"), socket.gaierror(8, "nodename nor servname provided"))
    failure = describe(error, url="https://nowhere.test")
    assert failure.message == "Could not resolve nowhere.test: nodename nor servname provided"


def test_refused_connection() -> None:
    connection = urllib3.connection.HTTPSConnection("octox.test")
    refused = urllib3.exceptions.NewConnectionError(connection, "Failed to establish a new connection")
    refused.__cause__ = ConnectionRefusedError(61, "Connection refused")
    retries = urllib3.exceptions.MaxRetryError(POOL, "/api/token/token", refused)
    error = chain(APIConnectionError("Could not reach"), requests.exceptions.ConnectionError(retries))

    failure = describe(error, url="https://octox.test")

    assert failure.message == "Could not connect to octox.test: Connection refused"
    assert failure.exit_code is ExitCode.CONNECTION


def test_connection_error_without_a_cause_or_url() -> None:
    failure = describe(APIConnectionError("Could not reach the server"))
    assert failure.message == "Could not connect to the server: Could not reach the server"


def test_a_cyclic_cause_chain_ends() -> None:
    first, second = OSError("first"), OSError("second")
    first.__cause__, second.__cause__ = second, first
    failure = describe(chain(APIConnectionError("outer"), first))
    assert failure.message == "Could not connect to the server: second"
