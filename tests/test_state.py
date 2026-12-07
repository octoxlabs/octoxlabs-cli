from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest
import typer

from octoxlabs_cli.app import app
from octoxlabs_cli.settings import Overrides
from octoxlabs_cli.state import USER_AGENT, State, get_state
from octoxlabs_cli.token_cache import FileTokenCache

ENVIRON = {"OCTOXLABS_URL": "https://octox.test", "OCTOXLABS_TOKEN": "token"}


def test_settings_and_client_are_created_once() -> None:
    state = State(environ=ENVIRON)
    assert state.settings is state.settings
    assert state.client is state.client


def test_the_client_uses_the_file_token_cache(tmp_path: Path) -> None:
    state = State(environ={**ENVIRON, "XDG_CACHE_HOME": str(tmp_path)})
    with mock.patch("octoxlabs_cli.state.OctoxLabs") as client_class:
        state.client  # noqa: B018 - creates the client
    token_cache = client_class.call_args.kwargs["token_cache"]
    assert isinstance(token_cache, FileTokenCache)
    assert token_cache.directory == tmp_path / "octoxlabs" / "tokens"
    assert client_class.call_args.kwargs["user_agent"] == USER_AGENT


def test_the_token_cache_can_be_turned_off() -> None:
    state = State(overrides=Overrides(token_cache=False), environ=ENVIRON)
    with mock.patch("octoxlabs_cli.state.OctoxLabs") as client_class:
        state.client  # noqa: B018 - creates the client
    assert client_class.call_args.kwargs["token_cache"] is None


def test_the_client_keeps_the_sdk_timeout_unless_one_is_set() -> None:
    with mock.patch("octoxlabs_cli.state.OctoxLabs") as client_class:
        State(environ=ENVIRON).client  # noqa: B018 - creates the client
        State(overrides=Overrides(timeout=3), environ=ENVIRON).client  # noqa: B018 - creates the client
    default, given = client_class.call_args_list
    assert "timeout" not in default.kwargs
    assert given.kwargs["timeout"] == 3


def test_closing_without_a_client_does_nothing() -> None:
    State(environ={}).close()


@pytest.mark.parametrize(
    ("overrides", "environ", "expected"),
    [
        (Overrides(), {}, None),
        (Overrides(), {"OCTOXLABS_URL": "https://env.test"}, "https://env.test"),
        (Overrides(url="https://option.test"), {"OCTOXLABS_URL": "https://env.test"}, "https://option.test"),
    ],
)
def test_configured_url(overrides: Overrides, environ: dict[str, str], expected: str | None) -> None:
    assert State(overrides=overrides, environ=environ).configured_url() == expected


def test_get_state_requires_the_root_command() -> None:
    ctx = typer.Context(typer.main.get_command(app))
    with pytest.raises(RuntimeError, match="did not set up the state"):
        get_state(ctx)
