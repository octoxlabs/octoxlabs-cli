"""Exit codes, and the translation of errors into a message, a hint and an exit code.

The exit codes are part of the CLI's interface: scripts and agents branch on them, so a code never changes meaning.
"""

from __future__ import annotations

import socket
import ssl
from dataclasses import dataclass
from enum import IntEnum
from typing import Final
from urllib.parse import urlsplit

from octoxlabs import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    ConfigurationError,
    NotFoundError,
    OctoxLabsError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    WaitTimeoutError,
)

from octoxlabs_cli.env import ENV_TIMEOUT, ENV_TOKEN, ENV_URL, ENV_VERIFY_SSL


class ExitCode(IntEnum):
    """The exit status of a command."""

    OK = 0
    ERROR = 1
    """An error without a more specific code, such as an unexpected answer from the server."""
    USAGE = 2
    """Invalid command-line usage: an unknown option or a missing argument."""
    CONFIGURATION = 3
    """The URL or the API token is missing or invalid."""
    CONNECTION = 4
    """The server could not be reached: DNS, network, TLS or a timeout."""
    AUTHENTICATION = 5
    """The server refused the API token."""
    PERMISSION_DENIED = 6
    """The token's user is not allowed to do this."""
    NOT_FOUND = 7
    """The requested record does not exist."""
    BAD_REQUEST = 8
    """The server rejected the request's input, such as an invalid query."""
    RATE_LIMITED = 9
    """The server is limiting requests; retry later."""
    SERVER_ERROR = 10
    """The server failed to handle the request."""
    JOB_FAILED = 11
    """A job the command waited for, such as a discovery, finished with an error."""
    WAIT_TIMEOUT = 12
    """A job the command waited for did not finish in time; it goes on running on the server."""
    INTERRUPTED = 130
    """The command was interrupted with Ctrl-C."""


class CLIError(Exception):
    """An error raised by the CLI itself, with the exit code it ends the command with."""

    def __init__(self, message: str, *, exit_code: ExitCode = ExitCode.ERROR, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.hint = hint


@dataclass(frozen=True, slots=True)
class Failure:
    """How an error is reported: what went wrong, what to do about it, and the exit code."""

    message: str
    exit_code: ExitCode
    hint: str | None = None


SESSION_ONLY: Final = "session_only"
"""The ``code`` of a 403 for actions that need a browser session, whatever the user's role."""

_TOKEN_HINT = (
    f"Check {ENV_TOKEN}. Tokens expire after the lifetime chosen when they were generated; generate a new one "
    "under Account Settings → My API Token."
)

_STATUS_CODES: tuple[tuple[type[APIError], ExitCode, str | None], ...] = (
    (AuthenticationError, ExitCode.AUTHENTICATION, _TOKEN_HINT),
    (
        PermissionDeniedError,
        ExitCode.PERMISSION_DENIED,
        "The API token acts with its user's role and groups; an admin can change them under Settings → Users.",
    ),
    (NotFoundError, ExitCode.NOT_FOUND, None),
    (BadRequestError, ExitCode.BAD_REQUEST, None),
    (RateLimitError, ExitCode.RATE_LIMITED, "Wait a minute and try again."),
    (ServerError, ExitCode.SERVER_ERROR, None),
)


def describe(error: Exception, *, url: str | None = None) -> Failure:
    """Describe an error raised while running a command; ``url`` is the instance's address, when it is known."""
    if isinstance(error, CLIError):
        return Failure(error.message, error.exit_code, error.hint)
    if isinstance(error, ConfigurationError):
        return Failure(str(error), ExitCode.CONFIGURATION, f"Set {ENV_URL} to the address of your instance.")
    if isinstance(error, APIConnectionError):
        return _describe_connection_error(error, urlsplit(url).netloc if url else "the server")
    if isinstance(error, WaitTimeoutError):
        return Failure(str(error), ExitCode.WAIT_TIMEOUT, "The job goes on running on the server.")
    if isinstance(error, PermissionDeniedError) and error.code == SESSION_ONLY:
        return Failure(
            "This action needs a browser session; API tokens cannot perform it, whatever the user's role",
            ExitCode.PERMISSION_DENIED,
            "Do it in the web interface.",
        )
    if isinstance(error, APIError):
        for error_class, exit_code, hint in _STATUS_CODES:
            if isinstance(error, error_class):
                return Failure(str(error), exit_code, hint)
    if isinstance(error, OctoxLabsError):
        return Failure(str(error), ExitCode.ERROR)
    if isinstance(error, OSError):  # a file the command reads or writes
        where = f"{error.filename}: " if error.filename else ""
        return Failure(f"{where}{error.strerror or error}", ExitCode.ERROR)
    raise TypeError(f"Cannot describe {type(error).__name__}") from error


def _describe_connection_error(error: APIConnectionError, server: str) -> Failure:
    if isinstance(error, APITimeoutError):
        return Failure(
            f"{server} did not respond in time",
            ExitCode.CONNECTION,
            f"Check the network, or wait longer with --timeout or {ENV_TIMEOUT}.",
        )
    cause = _root_cause(error)
    if isinstance(cause, ssl.SSLCertVerificationError):
        return Failure(
            f"Could not verify the TLS certificate of {server}: {cause.verify_message or cause}",
            ExitCode.CONNECTION,
            "Point REQUESTS_CA_BUNDLE at the CA bundle that signed the certificate, or, for a server you trust, "
            f"set {ENV_VERIFY_SSL}=false.",
        )
    if isinstance(cause, socket.gaierror):
        return Failure(f"Could not resolve {server}: {cause.strerror}", ExitCode.CONNECTION, f"Check {ENV_URL}.")
    reason = cause.strerror if isinstance(cause, OSError) and cause.strerror else str(cause)
    return Failure(
        f"Could not connect to {server}: {reason}",
        ExitCode.CONNECTION,
        "Check the URL, and that this machine can reach the server.",
    )


def _root_cause(error: BaseException) -> BaseException:
    """The innermost exception: requests and urllib3 wrap the one that matters several times."""
    seen = {id(error)}
    current = error
    while True:
        reason = getattr(current, "reason", None)  # urllib3's MaxRetryError keeps the cause here
        if isinstance(reason, BaseException):
            following: BaseException | None = reason
        elif current.args and isinstance(current.args[0], BaseException):  # requests wraps urllib3's error
            following = current.args[0]
        else:
            following = current.__cause__ or current.__context__
        if following is None or id(following) in seen:
            return current
        seen.add(id(following))
        current = following
