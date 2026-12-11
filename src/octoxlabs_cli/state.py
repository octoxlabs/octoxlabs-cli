"""The state of one run, shared by the root options and the command that runs."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import partial

import typer
from octoxlabs import OctoxLabs

from octoxlabs_cli._version import __version__
from octoxlabs_cli.env import ENV_URL
from octoxlabs_cli.settings import Overrides, Settings, env_value, load_settings
from octoxlabs_cli.token_cache import FileTokenCache, default_directory

USER_AGENT = f"octoxlabs-cli/{__version__}"


@dataclass(kw_only=True)
class State:
    """The root options, and the client built from them on first use."""

    overrides: Overrides = field(default_factory=Overrides)
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    _settings: Settings | None = field(default=None, init=False, repr=False)
    _client: OctoxLabs | None = field(default=None, init=False, repr=False)

    @property
    def settings(self) -> Settings:
        """The resolved settings; reading them fails when the URL or the token is missing."""
        if self._settings is None:
            self._settings = load_settings(self.overrides, self.environ)
        return self._settings

    @property
    def client(self) -> OctoxLabs:
        """The API client. Commands that do not reach the server never create it."""
        if self._client is None:
            self._client = self.new_client(token_cache=self.settings.token_cache)
        return self._client

    def new_client(self, *, token_cache: bool) -> OctoxLabs:
        """A client of its own, which the caller closes. Without the token cache, it exchanges the API token."""
        settings = self.settings
        client = partial(
            OctoxLabs,
            settings.url,
            settings.token,
            verify=settings.verify_ssl,
            user_agent=USER_AGENT,
            api_prefix=settings.api_prefix,
            token_cache=FileTokenCache(default_directory(self.environ)) if token_cache else None,
        )
        # Without a timeout of its own, the client keeps the SDK's defaults.
        return client() if settings.timeout is None else client(timeout=settings.timeout)

    def configured_url(self) -> str | None:
        """The instance's address, if one is set, without failing when the settings are incomplete."""
        if self._settings is not None:
            return self._settings.url
        return self.overrides.url or env_value(self.environ, ENV_URL)

    def close(self) -> None:
        """Release the client's connections."""
        if self._client is not None:
            self._client.close()


def get_state(ctx: typer.Context) -> State:
    """The state the root command stored on the context."""
    state = ctx.find_object(State)
    if state is None:
        raise RuntimeError("The root command did not set up the state")
    return state
