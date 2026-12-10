from __future__ import annotations

import pytest

from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.settings import (
    Overrides,
    Settings,
    env_flag,
    env_seconds,
    env_value,
    load_settings,
    parse_seconds,
)

URL = "https://octox.test"
TOKEN = "secret-token"


def test_settings_come_from_the_environment() -> None:
    settings = load_settings(Overrides(), {"OCTOXLABS_URL": URL, "OCTOXLABS_TOKEN": TOKEN})
    assert settings == Settings(url=URL, token=TOKEN, verify_ssl=True, token_cache=True)


def test_options_override_the_environment() -> None:
    environ = {
        "OCTOXLABS_URL": URL,
        "OCTOXLABS_TOKEN": TOKEN,
        "OCTOXLABS_VERIFY_SSL": "true",
        "OCTOXLABS_NO_TOKEN_CACHE": "false",
    }
    overrides = Overrides(url="https://other.test", verify_ssl=False, token_cache=False)
    settings = load_settings(overrides, environ)
    assert settings == Settings(url="https://other.test", token=TOKEN, verify_ssl=False, token_cache=False)


def test_environment_flags() -> None:
    environ = {
        "OCTOXLABS_URL": URL,
        "OCTOXLABS_TOKEN": TOKEN,
        "OCTOXLABS_VERIFY_SSL": "off",
        "OCTOXLABS_NO_TOKEN_CACHE": "1",
    }
    settings = load_settings(Overrides(), environ)
    assert settings.verify_ssl is False
    assert settings.token_cache is False


def test_the_token_is_not_in_the_repr() -> None:
    assert TOKEN not in repr(Settings(url=URL, token=TOKEN))


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({}, "OCTOXLABS_URL and OCTOXLABS_TOKEN are not set"),
        ({"OCTOXLABS_TOKEN": TOKEN}, "OCTOXLABS_URL is not set"),
        ({"OCTOXLABS_URL": URL, "OCTOXLABS_TOKEN": "  "}, "OCTOXLABS_TOKEN is not set"),
    ],
)
def test_missing_settings(environ: dict[str, str], message: str) -> None:
    with pytest.raises(CLIError) as raised:
        load_settings(Overrides(), environ)
    assert raised.value.message == message
    assert raised.value.exit_code is ExitCode.CONFIGURATION
    assert raised.value.hint is not None
    for name in ("OCTOXLABS_URL", "OCTOXLABS_TOKEN"):
        assert (name in raised.value.hint) is (name in message)


def test_the_url_option_satisfies_a_missing_url() -> None:
    settings = load_settings(Overrides(url=URL), {"OCTOXLABS_TOKEN": TOKEN})
    assert settings.url == URL


def test_env_value_strips_and_ignores_blanks() -> None:
    assert env_value({"NAME": "  value "}, "NAME") == "value"
    assert env_value({"NAME": "   "}, "NAME") is None
    assert env_value({}, "NAME") is None


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_env_flag_true(value: str) -> None:
    assert env_flag({"NAME": value}, "NAME", default=False) is True


@pytest.mark.parametrize("value", ["0", "false", "False", "no", "off"])
def test_env_flag_false(value: str) -> None:
    assert env_flag({"NAME": value}, "NAME", default=True) is False


def test_env_flag_default() -> None:
    assert env_flag({}, "NAME", default=True) is True
    assert env_flag({"NAME": ""}, "NAME", default=False) is False


def test_env_flag_rejects_other_values() -> None:
    with pytest.raises(CLIError, match="NAME must be true or false, not 'maybe'") as raised:
        env_flag({"NAME": "maybe"}, "NAME", default=True)
    assert raised.value.exit_code is ExitCode.CONFIGURATION


def test_timeout_comes_from_the_environment_or_the_option() -> None:
    environ = {"OCTOXLABS_URL": URL, "OCTOXLABS_TOKEN": TOKEN, "OCTOXLABS_TIMEOUT": "2.5"}
    assert load_settings(Overrides(), {**environ, "OCTOXLABS_TIMEOUT": ""}).timeout is None
    assert load_settings(Overrides(), environ).timeout == 2.5
    assert load_settings(Overrides(timeout=7), environ).timeout == 7


@pytest.mark.parametrize(("value", "expected"), [("3", 3.0), ("0.5", 0.5), ("0", None), ("-1", None), ("abc", None)])
def test_parse_seconds(value: str, expected: float | None) -> None:
    assert parse_seconds(value) == expected


@pytest.mark.parametrize("value", ["nan", "inf"])
def test_parse_seconds_rejects_non_finite_numbers(value: str) -> None:
    assert parse_seconds(value) is None


def test_env_seconds_rejects_other_values() -> None:
    with pytest.raises(CLIError) as excinfo:
        env_seconds({"OCTOXLABS_TIMEOUT": "soon"}, "OCTOXLABS_TIMEOUT")
    assert excinfo.value.message == "OCTOXLABS_TIMEOUT must be a number of seconds greater than 0, not 'soon'"
    assert excinfo.value.exit_code is ExitCode.CONFIGURATION


# -- Developer mode -----------------------------------------------------------------------------------------------


def test_dev_mode_uses_the_development_server_by_default() -> None:
    settings = load_settings(Overrides(), {"OCTOXLABS_DEV": "true", "OCTOXLABS_TOKEN": TOKEN, "OCTOXLABS_URL": URL})

    assert (settings.url, settings.token, settings.dev, settings.api_prefix) == (
        "http://localhost:8000",
        TOKEN,
        True,
        "",
    )


def test_dev_mode_has_its_own_url_and_token() -> None:
    environ = {"OCTOXLABS_DEV_URL": "http://127.0.0.1:9000", "OCTOXLABS_DEV_TOKEN": "dev", "OCTOXLABS_TOKEN": TOKEN}

    settings = load_settings(Overrides(dev=True), environ)

    assert (settings.url, settings.token) == ("http://127.0.0.1:9000", "dev")


def test_the_url_option_wins_in_dev_mode() -> None:
    settings = load_settings(Overrides(dev=True, url="http://dev.test:8001"), {"OCTOXLABS_TOKEN": TOKEN})

    assert settings.url == "http://dev.test:8001"


def test_the_option_turns_dev_mode_off() -> None:
    settings = load_settings(
        Overrides(dev=False), {"OCTOXLABS_DEV": "true", "OCTOXLABS_URL": URL, "OCTOXLABS_TOKEN": TOKEN}
    )

    assert (settings.url, settings.dev, settings.api_prefix) == (URL, False, "/api")


def test_dev_mode_without_a_token() -> None:
    with pytest.raises(CLIError) as caught:
        load_settings(Overrides(dev=True), {})

    assert caught.value.message == "OCTOXLABS_DEV_TOKEN or OCTOXLABS_TOKEN is not set"
    assert caught.value.hint is not None
    assert "OCTOXLABS_DEV_TOKEN" in caught.value.hint
