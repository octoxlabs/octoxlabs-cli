from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
import requests
import responses

from octoxlabs_cli.errors import ExitCode
from tests.conftest import API_TOKEN, BASE_URL, INSTANCE_URL, PING_URL, TOKEN_URL, make_jwt, run

pytestmark = pytest.mark.usefixtures("configured")


@pytest.mark.usefixtures("token_exchange")
def test_ping_as_json(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, json={"pong": "ok"})

    result = run("ping")

    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["ok"] is True
    assert data["url"] == BASE_URL
    assert isinstance(data["elapsed_ms"], int)
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
def test_ping_as_a_sentence(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, json={"pong": "ok"})
    result = run("ping", "-o", "table")
    assert result.exit_code == 0
    assert result.stdout.startswith(f"Connected to {BASE_URL} in ")


@pytest.mark.usefixtures("token_exchange")
def test_output_format_from_the_environment(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    mocked.get(PING_URL, json={"pong": "ok"})
    monkeypatch.setenv("OCTOXLABS_OUTPUT", "jsonl")
    result = run("ping")
    assert result.stdout.count("\n") == 1
    assert json.loads(result.stdout)["ok"] is True


def test_an_unknown_output_format_is_a_usage_error() -> None:
    result = run("ping", "-o", "xml")
    assert result.exit_code == ExitCode.USAGE


@pytest.mark.usefixtures("token_exchange")
def test_unexpected_pong(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, json={"pong": "no"})
    result = run("ping")
    assert result.exit_code == ExitCode.ERROR
    assert result.stdout == ""
    assert result.stderr == f"Error: {BASE_URL} answered the ping with an unexpected response\n"


def test_the_access_token_is_cached_between_runs(mocked: responses.RequestsMock, cache_dir: Path) -> None:
    exchange = mocked.post(TOKEN_URL, json={"access": make_jwt()}, status=201)
    ping = mocked.get(PING_URL, json={"pong": "ok"})

    assert run("ping").exit_code == 0
    assert run("ping").exit_code == 0

    assert exchange.call_count == 1
    assert ping.call_count == 2
    files = list(cache_dir.iterdir())
    assert len(files) == 1
    assert API_TOKEN not in files[0].read_text()


@pytest.mark.parametrize("disable", [("--no-token-cache",), ()])
def test_the_token_cache_can_be_turned_off(
    mocked: responses.RequestsMock,
    monkeypatch: pytest.MonkeyPatch,
    cache_dir: Path,
    disable: tuple[str, ...],
) -> None:
    if not disable:
        monkeypatch.setenv("OCTOXLABS_NO_TOKEN_CACHE", "true")
    exchange = mocked.post(TOKEN_URL, json={"access": make_jwt()}, status=201)
    mocked.get(PING_URL, json={"pong": "ok"})

    assert run(*disable, "ping").exit_code == 0
    assert run(*disable, "ping").exit_code == 0

    assert exchange.call_count == 2
    assert not cache_dir.exists()


def test_the_url_option_overrides_the_environment(mocked: responses.RequestsMock) -> None:
    mocked.post("https://other.test/api/api/token/token", json={"access": make_jwt()}, status=201)
    mocked.get("https://other.test/api/api/ping", json={"pong": "ok"})
    result = run("--url", "https://other.test", "ping")
    assert json.loads(result.stdout)["url"] == "https://other.test/api"


@pytest.mark.parametrize(
    ("args", "env", "verify"),
    [
        ((), None, True),
        (("--no-verify-ssl",), None, False),
        ((), "false", False),
        (("--verify-ssl",), "false", True),
    ],
)
def test_tls_verification(
    monkeypatch: pytest.MonkeyPatch, args: tuple[str, ...], env: str | None, verify: bool
) -> None:
    if env is not None:
        monkeypatch.setenv("OCTOXLABS_VERIFY_SSL", env)
    with mock.patch("octoxlabs_cli.state.OctoxLabs") as client_class:
        client_class.return_value.ping.return_value = True
        client_class.return_value.base_url = BASE_URL
        result = run(*args, "ping")
    assert result.exit_code == 0, result.stderr
    assert client_class.call_args.args == (INSTANCE_URL, API_TOKEN)
    assert client_class.call_args.kwargs["verify"] is verify
    assert client_class.call_args.kwargs["user_agent"].startswith("octoxlabs-cli/")
    client_class.return_value.close.assert_called_once_with()


@pytest.mark.parametrize(
    ("status", "exit_code"),
    [
        (400, ExitCode.BAD_REQUEST),
        (403, ExitCode.PERMISSION_DENIED),
        (404, ExitCode.NOT_FOUND),
        (405, ExitCode.ERROR),
        (429, ExitCode.RATE_LIMITED),
        (500, ExitCode.SERVER_ERROR),
    ],
)
@pytest.mark.usefixtures("token_exchange")
def test_http_errors_set_the_exit_code(mocked: responses.RequestsMock, status: int, exit_code: ExitCode) -> None:
    mocked.get(PING_URL, json={"detail": "Nope."}, status=status)
    result = run("ping")
    assert result.exit_code == exit_code
    assert result.stdout == ""
    assert result.stderr.startswith(f"Error: {status}: Nope.\n")


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_api_token(mocked: responses.RequestsMock, status: int) -> None:
    mocked.post(TOKEN_URL, json={"detail": "Invalid token."}, status=status)
    result = run("ping")
    assert result.exit_code == ExitCode.AUTHENTICATION
    assert "Error: " in result.stderr
    assert "Hint: Check OCTOXLABS_TOKEN." in result.stderr


def test_an_unreachable_server(mocked: responses.RequestsMock) -> None:
    mocked.post(TOKEN_URL, body=requests.ConnectionError("Connection refused"))
    result = run("ping")
    assert result.exit_code == ExitCode.CONNECTION
    assert result.stderr.startswith("Error: Could not connect to octox.test: Connection refused\n")


def test_missing_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OCTOXLABS_TOKEN")
    result = run("ping")
    assert result.exit_code == ExitCode.CONFIGURATION
    assert result.stderr.startswith("Error: OCTOXLABS_TOKEN is not set\nHint: Set OCTOXLABS_TOKEN")


def test_an_invalid_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_URL", "ftp://octox.test")
    result = run("ping")
    assert result.exit_code == ExitCode.CONFIGURATION
    assert "Invalid Octox Labs URL" in result.stderr
