"""Where the CLI finds the instance's URL and API token, and how it connects.

Every setting comes from the first source that has it, in this order: a command-line option, then an environment
variable. A configuration file will be the next source; commands only ever see the resolved :class:`Settings`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from octoxlabs_cli.env import (
    ENV_DEV,
    ENV_DEV_TOKEN,
    ENV_DEV_URL,
    ENV_NO_TOKEN_CACHE,
    ENV_TIMEOUT,
    ENV_TOKEN,
    ENV_URL,
    ENV_VERIFY_SSL,
)
from octoxlabs_cli.errors import CLIError, ExitCode

DEV_URL: Final = "http://localhost:8000"
"""Where the backend's development server listens by default."""
API_PREFIX: Final = "/api"
"""The path the web server of an installation serves the API under; the development server serves it at its root."""

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


@dataclass(frozen=True, slots=True, kw_only=True)
class Overrides:
    """Settings given as command-line options. ``None`` means the option was not given."""

    url: str | None = None
    verify_ssl: bool | None = None
    token_cache: bool | None = None
    timeout: float | None = None
    dev: bool | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Settings:
    """The resolved settings of one run."""

    url: str
    token: str = field(repr=False)
    verify_ssl: bool = True
    token_cache: bool = True
    timeout: float | None = None
    """Seconds to wait for the server; ``None`` keeps the SDK's defaults."""
    dev: bool = False
    """Whether the CLI talks to a backend's development server instead of an installation."""

    @property
    def api_prefix(self) -> str:
        return "" if self.dev else API_PREFIX


def load_settings(overrides: Overrides, environ: Mapping[str, str]) -> Settings:
    """Resolve the settings, or raise :class:`CLIError` when the URL or the token is missing or invalid.

    In developer mode the URL comes from ``OCTOXLABS_DEV_URL`` (the development server's address by default) and
    the token from ``OCTOXLABS_DEV_TOKEN``, falling back to ``OCTOXLABS_TOKEN``: one switch moves between an
    installation and a local backend without touching the other variables.
    """
    dev = overrides.dev if overrides.dev is not None else env_flag(environ, ENV_DEV, default=False)
    if dev:
        url: str | None = overrides.url or env_value(environ, ENV_DEV_URL) or DEV_URL
        token = env_value(environ, ENV_DEV_TOKEN) or env_value(environ, ENV_TOKEN)
    else:
        url = overrides.url or env_value(environ, ENV_URL)
        token = env_value(environ, ENV_TOKEN)

    if not url or not token:
        token_names = f"{ENV_DEV_TOKEN} or {ENV_TOKEN}" if dev else ENV_TOKEN
        missing = [name for name, value in ((ENV_URL, url), (token_names, token)) if not value]
        raise CLIError(
            f"{' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set",
            exit_code=ExitCode.CONFIGURATION,
            hint=_missing_hint(missing, dev=dev),
        )

    verify_ssl = overrides.verify_ssl
    if verify_ssl is None:
        verify_ssl = env_flag(environ, ENV_VERIFY_SSL, default=True)
    token_cache = overrides.token_cache
    if token_cache is None:
        token_cache = not env_flag(environ, ENV_NO_TOKEN_CACHE, default=False)
    timeout = overrides.timeout if overrides.timeout is not None else env_seconds(environ, ENV_TIMEOUT)
    return Settings(url=url, token=token, verify_ssl=verify_ssl, token_cache=token_cache, timeout=timeout, dev=dev)


def env_value(environ: Mapping[str, str], name: str) -> str | None:
    """The value of an environment variable, or ``None`` when it is unset or blank."""
    return environ.get(name, "").strip() or None


def env_flag(environ: Mapping[str, str], name: str, *, default: bool) -> bool:
    """Read a boolean environment variable: ``1``/``true``/``yes``/``on`` or ``0``/``false``/``no``/``off``."""
    value = env_value(environ, name)
    if value is None:
        return default
    if value.lower() in _TRUE:
        return True
    if value.lower() in _FALSE:
        return False
    raise CLIError(
        f"{name} must be true or false, not {value!r}",
        exit_code=ExitCode.CONFIGURATION,
    )


def parse_seconds(value: str) -> float | None:
    """A number of seconds greater than 0, or ``None`` when ``value`` is not one."""
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def env_seconds(environ: Mapping[str, str], name: str) -> float | None:
    """Read a duration in seconds from an environment variable; ``None`` when it is unset."""
    value = env_value(environ, name)
    if value is None:
        return None
    seconds = parse_seconds(value)
    if seconds is None:
        raise CLIError(
            f"{name} must be a number of seconds greater than 0, not {value!r}",
            exit_code=ExitCode.CONFIGURATION,
        )
    return seconds


def _missing_hint(missing: list[str], *, dev: bool) -> str:
    if dev:
        return (
            f"Set {ENV_DEV_TOKEN} to an API token of your development server, generated under Account Settings → "
            "My API Token."
        )
    lines = []
    if ENV_URL in missing:
        lines.append(
            f"Set {ENV_URL}, or pass --url, with the address of your instance, such as https://octox.example.com."
        )
    if ENV_TOKEN in missing:
        lines.append(f"Set {ENV_TOKEN} to an API token, generated under Account Settings → My API Token.")
    return "\n".join(lines)
