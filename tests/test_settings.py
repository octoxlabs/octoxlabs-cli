from __future__ import annotations

import pytest

from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.settings import Overrides, Settings, env_flag, env_value, load_settings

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
