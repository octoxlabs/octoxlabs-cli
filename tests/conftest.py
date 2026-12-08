from __future__ import annotations

import base64
import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import responses
import typer.rich_utils
from typer.testing import CliRunner, Result

from octoxlabs_cli.app import _StderrHandler, app

INSTANCE_URL = "https://octox.test"
BASE_URL = f"{INSTANCE_URL}/api"
TOKEN_URL = f"{BASE_URL}/api/token/token"
PING_URL = f"{BASE_URL}/api/ping"
API_TOKEN = "0123456789abcdef0123456789abcdef01234567"


def make_jwt(expires_in: float = 900, **claims: Any) -> str:
    """An unsigned JWT; the SDK only reads its expiry."""

    def encode(part: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=").decode()

    payload = {"exp": int(time.time() + expires_in), **claims}
    return f"{encode({'alg': 'HS256', 'typ': 'JWT'})}.{encode(payload)}.signature"


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Start every test without Octox Labs or colour settings, and with the token cache in a temporary directory."""
    for name in (
        "OCTOXLABS_URL",
        "OCTOXLABS_TOKEN",
        "OCTOXLABS_VERIFY_SSL",
        "OCTOXLABS_NO_TOKEN_CACHE",
        "OCTOXLABS_OUTPUT",
        "OCTOXLABS_DEBUG",
        "OCTOXLABS_TIMEOUT",
        "OCTOXLABS_NO_UPDATE_CHECK",
        # Rich reads these when it writes; they would add colour codes to the output tests read.
        "FORCE_COLOR",
        "TTY_COMPATIBLE",
        "TTY_INTERACTIVE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


@pytest.fixture(autouse=True)
def plain_usage_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep Typer's usage errors free of colour codes on CI.

    Typer decides at import time to colour its output when GITHUB_ACTIONS, FORCE_COLOR or PY_COLORS is set, which
    would split the words tests look for.
    """
    monkeypatch.setattr(typer.rich_utils, "FORCE_TERMINAL", None)


@pytest.fixture(autouse=True)
def reset_logging() -> Iterator[None]:
    """Undo the logging set up by a run, so that one test's --debug does not reach the next."""
    yield
    for name in ("octoxlabs", "octoxlabs_cli"):
        logger = logging.getLogger(name)
        for handler in [h for h in logger.handlers if isinstance(h, _StderrHandler)]:
            logger.removeHandler(handler)
        logger.setLevel(logging.NOTSET)
        logger.propagate = True


@pytest.fixture
def cache_dir(tmp_path: Path) -> Path:
    return tmp_path / "cache" / "octoxlabs" / "tokens"


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_URL", INSTANCE_URL)
    monkeypatch.setenv("OCTOXLABS_TOKEN", API_TOKEN)


@pytest.fixture
def mocked() -> Iterator[responses.RequestsMock]:
    with responses.RequestsMock(assert_all_requests_are_fired=True) as mock:
        yield mock


@pytest.fixture
def token_exchange(mocked: responses.RequestsMock) -> responses.BaseResponse:
    response: responses.BaseResponse = mocked.post(TOKEN_URL, json={"access": make_jwt()}, status=201)
    return response


def run(*args: str, stdin: str | None = None) -> Result:
    """Run the CLI in-process, with separate standard output and error, and ``stdin`` as its input."""
    return CliRunner().invoke(app, list(args), input=stdin)
