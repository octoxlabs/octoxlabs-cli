"""Check, one step at a time, everything between this machine and the instance.

Each step checks one thing commands rely on: the settings, the network, TLS, the API, the API token, the user, the
server, the clocks, and the CLI itself. A step that needs an earlier one is skipped when that one fails, so that the
report names the first problem rather than its consequences, with how to fix it.
"""

from __future__ import annotations

import os
import platform
import socket
import ssl
import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any, Final
from urllib.parse import urlsplit

import octoxlabs
import requests
import urllib3
from octoxlabs import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    OctoxLabs,
    OctoxLabsError,
    PermissionDeniedError,
)
from octoxlabs.models import CurrentUser
from requests.utils import DEFAULT_CA_BUNDLE_PATH, get_environ_proxies

from octoxlabs_cli._version import __version__
from octoxlabs_cli.env import ENV_DEV_TOKEN, ENV_DEV_URL, ENV_NO_TOKEN_CACHE, ENV_NO_UPDATE_CHECK, ENV_TOKEN, ENV_URL
from octoxlabs_cli.errors import TOKEN_HINT, CLIError, ExitCode, describe
from octoxlabs_cli.settings import DEV_URL, Settings, env_flag, env_value
from octoxlabs_cli.state import USER_AGENT, State
from octoxlabs_cli.token_cache import default_directory
from octoxlabs_cli.updates import (
    PACKAGE,
    InstallMethod,
    UpdateCheckError,
    current_version,
    detect_installation,
    latest_version,
)

PING_PATH: Final = "/api/ping"
"""Answers with JSON, 401 without a token: an answer shows the API, not a web page, is at the address."""
CONNECT_TIMEOUT: Final = 10.0
"""Seconds to wait for a connection, unless a timeout is set; the SDK waits as long."""
CERTIFICATE_WARNING_DAYS: Final = 30
CLOCK_SKEW_WARNING: Final = 60.0
"""Seconds this machine's clock may be off the server's before it is worth a warning."""
UPDATE_CHECK_TIMEOUT: Final = 5.0

_HTTPS_PORT: Final = 443
_HTTP_PORT: Final = 80
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


class Status(StrEnum):
    OK = "ok"
    WARNING = "warning"
    """Commands work, but something deserves attention."""
    FAILED = "failed"
    SKIPPED = "skipped"
    """Not checked: an earlier step failed, or the step does not apply."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Check:
    """The result of one step."""

    name: str
    status: Status
    detail: str
    hint: str | None = None
    exit_code: ExitCode = ExitCode.OK
    """The exit code a failed step ends the command with."""
    data: dict[str, Any] = field(default_factory=dict)
    """What the step found, for programs."""

    def record(self) -> dict[str, Any]:
        return {"check": self.name, "status": self.status.value, "detail": self.detail, "hint": self.hint} | (
            {"data": self.data} if self.data else {}
        )


TITLES: Final = {
    "configuration": "Configuration",
    "network": "Network",
    "tls": "TLS",
    "api": "API",
    "token": "API token",
    "user": "User",
    "server": "Server",
    "clock": "Clock",
    "cli": "CLI",
    "token_cache": "Token cache",
}


class Network:
    """The socket operations of the network and TLS steps."""

    def resolve(self, host: str, port: int) -> list[str]:
        return [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]

    def connect(self, host: str, port: int, timeout: float) -> str:
        """Open a TCP connection and return the address it reached."""
        with socket.create_connection((host, port), timeout=timeout) as connection:
            return str(connection.getpeername()[0])

    def handshake(
        self, host: str, port: int, timeout: float, context: ssl.SSLContext
    ) -> tuple[dict[str, Any], str | None]:
        """Complete a TLS handshake and return the server's certificate, as verified, and the TLS version."""
        with (
            socket.create_connection((host, port), timeout=timeout) as connection,
            context.wrap_socket(connection, server_hostname=host) as tls,
        ):
            return dict(tls.getpeercert() or {}), tls.version()


class Doctor:
    """Runs the steps, in order, for the settings of one run."""

    def __init__(self, state: State, *, network: Network | None = None) -> None:
        self._state = state
        self._network = network or Network()
        self._settings: Settings | None = None
        self._token_from = ENV_TOKEN
        self._client: OctoxLabs | None = None
        self._user: CurrentUser | None = None
        self._server_date: datetime | None = None
        self._answered_at: datetime | None = None

    def run(self, progress: Callable[[str], None] = lambda text: None) -> list[Check]:
        checks: list[Check] = []
        steps: tuple[tuple[str, str, Callable[[], Check]], ...] = (
            ("configuration", "Reading the settings", self._configuration),
            ("network", "Connecting", self._network_step),
            ("tls", "Checking the certificate", self._tls),
            ("api", "Calling the API", self._api),
            ("token", "Exchanging the API token", self._token),
            ("user", "Reading the user", self._user_step),
            ("server", "Reading the server's version", self._server),
        )
        try:
            for name, text, step in steps:
                failed = next((check for check in checks if check.status is Status.FAILED), None)
                if failed is not None:
                    checks.append(_skipped(name, f"{TITLES[failed.name]} failed"))
                    continue
                progress(f"{text}…")
                checks.append(step())
        finally:
            if self._client is not None:
                self._client.close()
        progress("Checking the CLI…")
        checks += [self._clock(), self._cli(), self._token_cache()]
        return checks

    # The connection

    def _configuration(self) -> Check:
        try:
            settings = self._state.settings
            self._client = self._state.new_client(token_cache=False)
        except (CLIError, OctoxLabsError) as error:
            failure = describe(error)
            return _failed("configuration", failure.message, failure.hint, failure.exit_code)
        self._settings = settings

        url_from, token_from = self._sources(settings)
        self._token_from = token_from
        parts = [f"{settings.url} (from {url_from})", f"token from {token_from}"]
        if self._scheme == "https":
            parts.append(f"TLS verification {'on' if settings.verify_ssl else 'off'}")
        if settings.dev:
            parts.append("developer mode")
        data = {
            "url": settings.url,
            "api_url": self._api_url,
            "url_from": url_from,
            "token_from": token_from,
            "verify_ssl": settings.verify_ssl,
            "dev": settings.dev,
            "timeout": settings.timeout,
        }
        detail = ", ".join(parts)
        if self._scheme == "http" and not settings.dev and self._host not in _LOOPBACK:
            return Check(
                name="configuration",
                status=Status.WARNING,
                detail=f"{detail}; the API token travels unencrypted over http",
                hint="Use the https:// address of the instance.",
                data=data,
            )
        return Check(name="configuration", status=Status.OK, detail=detail, data=data)

    def _sources(self, settings: Settings) -> tuple[str, str]:
        environ = self._state.environ
        if self._state.overrides.url:
            url_from = "--url"
        elif settings.dev:
            url_from = ENV_DEV_URL if env_value(environ, ENV_DEV_URL) else "the default of --dev"
        else:
            url_from = ENV_URL
        token_from = ENV_DEV_TOKEN if settings.dev and env_value(environ, ENV_DEV_TOKEN) else ENV_TOKEN
        return url_from, token_from

    def _network_step(self) -> Check:
        proxy = self._proxy()
        host, port = (self._host, self._port) if proxy is None else _host_and_port(proxy)
        target = f"{host}:{port}" if proxy is None else f"the proxy {proxy}"
        timeout = self._connect_timeout
        try:
            self._network.resolve(host, port)
        except socket.gaierror as error:
            hint = (
                "Check the proxy in HTTPS_PROXY or HTTP_PROXY."
                if proxy
                else "Check the host name in the URL, and this machine's DNS."
            )
            return _failed("network", f"Could not resolve {host}: {error.strerror}", hint, ExitCode.CONNECTION)
        started = time.perf_counter()
        try:
            address = self._network.connect(host, port, timeout)
        except TimeoutError:
            return _failed(
                "network",
                f"{target} did not accept a connection within {timeout:g} s",
                f"A firewall may be dropping it: ask for port {port} of {host} to be opened to this machine.",
                ExitCode.CONNECTION,
            )
        except ConnectionRefusedError:
            if self._require_settings().dev:
                hint = f"Start the backend's development server, or set {ENV_DEV_URL} to where it listens."
            else:
                hint = (
                    "Check the port in the URL: an installation serves the API on the port of its web interface, "
                    "443 by default."
                )
            return _failed("network", f"{host} refused the connection on port {port}", hint, ExitCode.CONNECTION)
        except OSError as error:
            return _failed(
                "network",
                f"Could not connect to {target}: {error.strerror or error}",
                "Check that this machine can reach the server.",
                ExitCode.CONNECTION,
            )
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        reached = f"{host} ({address}), port {port}" if proxy is None else f"through the proxy {proxy} ({address})"
        return Check(
            name="network",
            status=Status.OK,
            detail=f"{reached}, connected in {elapsed_ms} ms",
            data={"host": host, "port": port, "address": address, "proxy": proxy, "elapsed_ms": elapsed_ms},
        )

    def _tls(self) -> Check:
        if self._scheme != "https":
            return _skipped("tls", "the URL is http://: the connection is not encrypted")
        if self._proxy() is not None:
            return _skipped("tls", "the connection goes through a proxy; the API step checks it")
        verify = self._verify_ssl
        try:
            certificate, version = self._network.handshake(
                self._host, self._port, self._connect_timeout, self._tls_context()
            )
        except ssl.SSLCertVerificationError as error:
            reason = getattr(error, "verify_message", None) or str(error)
            if not verify:
                return Check(
                    name="tls",
                    status=Status.OK,
                    detail=f"certificate not trusted ({reason}); verification is off",
                    data={"trusted": False},
                )
            return _failed(
                "tls",
                f"The certificate of {self._host} is not trusted: {reason}",
                "Point REQUESTS_CA_BUNDLE at the CA bundle that signed it, or, for a server you trust, turn "
                "verification off with OCTOXLABS_VERIFY_SSL=false.",
                ExitCode.CONNECTION,
            )
        except ssl.SSLError as error:
            return _failed(
                "tls",
                f"The TLS handshake with {self._host} failed: {getattr(error, 'reason', None) or error}",
                f"Check that port {self._port} serves HTTPS.",
                ExitCode.CONNECTION,
            )
        except OSError as error:
            return _failed(
                "tls", f"Could not connect to {self._host}: {error.strerror or error}", None, ExitCode.CONNECTION
            )

        expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(certificate["notAfter"]), UTC)
        days = (expires - datetime.now(UTC)).days
        issuer = _name(certificate.get("issuer", ()))
        detail = ", ".join(
            part
            for part in (
                "trusted",
                version,
                f"issued by {issuer}" if issuer else None,
                f"expires {expires:%Y-%m-%d} (in {days} days)",
            )
            if part
        )
        data = {"trusted": True, "version": version, "issuer": issuer, "expires_at": expires, "days_left": days}
        if days < CERTIFICATE_WARNING_DAYS:
            return Check(
                name="tls",
                status=Status.WARNING,
                detail=detail,
                hint="Renew the instance's certificate: commands fail once it has expired.",
                data=data,
            )
        return Check(name="tls", status=Status.OK, detail=detail, data=data)

    def _api(self) -> Check:
        settings = self._require_settings()
        url = f"{self._api_url}{PING_PATH}"
        started = time.perf_counter()
        try:
            with warnings.catch_warnings():
                # Verification off is the user's choice: do not warn about it.
                warnings.simplefilter("ignore", urllib3.exceptions.InsecureRequestWarning)
                response = requests.get(
                    url,
                    headers={"Accept": "application/json", "User-Agent": USER_AGENT},
                    timeout=(self._connect_timeout, settings.timeout or 60.0),
                    verify=settings.verify_ssl,
                )
        except requests.RequestException as exc:
            error = APITimeoutError(str(exc)) if isinstance(exc, requests.Timeout) else APIConnectionError(str(exc))
            error.__cause__ = exc
            failure = describe(error, url=settings.url)
            return _failed("api", failure.message, failure.hint, failure.exit_code)
        self._answered_at = datetime.now(UTC)
        self._server_date = _http_date(response.headers.get("Date"))
        elapsed_ms = round((time.perf_counter() - started) * 1000)

        content_type = response.headers.get("Content-Type", "")
        if response.status_code >= 500:
            return _failed(
                "api",
                f"{self._api_url} answered {response.status_code} {response.reason}",
                "The instance may be starting, or failing: try again in a few minutes, and check its services if "
                "it goes on.",
                ExitCode.SERVER_ERROR,
            )
        if "json" not in content_type:
            what = "a web page" if "html" in content_type else (content_type or "an empty answer")
            return _failed(
                "api",
                f"{self._api_url} answers with {what}, not the Octox Labs API",
                self._url_hint(),
                ExitCode.CONFIGURATION,
            )
        if response.status_code not in (200, 401, 403):
            return _failed(
                "api",
                f"There is no Octox Labs API at {self._api_url} (HTTP {response.status_code})",
                self._url_hint(),
                ExitCode.CONFIGURATION,
            )
        return Check(
            name="api",
            status=Status.OK,
            detail=f"{self._api_url} answers in {elapsed_ms} ms",
            data={"api_url": self._api_url, "elapsed_ms": elapsed_ms},
        )

    def _url_hint(self) -> str:
        if self._require_settings().dev:
            return f"Check {ENV_DEV_URL}: a development server serves the API at its root, such as {DEV_URL}."
        return (
            f"Set {ENV_URL} to the address of the web interface, such as https://octox.example.com; the CLI adds "
            "/api. A proxy or load balancer in front of the instance must pass /api on to it. For a backend's "
            "development server, use --dev."
        )

    def _token(self) -> Check:
        client = self._require_client()
        started = time.perf_counter()
        try:
            self._user = client.me()
        except AuthenticationError:
            return _failed("token", "The server refused the API token", self._token_hint(), ExitCode.AUTHENTICATION)
        except OctoxLabsError as error:
            failure = describe(error, url=self._require_settings().url)
            return _failed("token", failure.message, failure.hint, failure.exit_code)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        return Check(
            name="token",
            status=Status.OK,
            detail=f"accepted, exchanged for an access token in {elapsed_ms} ms",
            data={"elapsed_ms": elapsed_ms},
        )

    def _token_hint(self) -> str:
        if not self._require_settings().dev:
            return TOKEN_HINT
        return (
            f"Check {self._token_from}: a development server has API tokens of its own, generated in its web "
            "interface under Account Settings → My API Token."
        )

    def _user_step(self) -> Check:
        user = self._require_user()
        groups = ", ".join(group.name for group in user.groups) or "none"
        who = ", ".join(part for part in (user.full_name, user.email) if part)
        parts = [
            f"{user.username} ({who})" if who else user.username,
            f"role {user.role}" if user.role else "no role",
            f"groups: {groups}",
        ]
        if user.company_name:
            parts.append(f"company {user.company_name}")
        if user.is_company_admin:
            parts.append("company admin")
        if user.role == "auditor":
            parts.append("can read, not change")
        return Check(
            name="user",
            status=Status.OK,
            detail=", ".join(parts),
            data={
                "username": user.username,
                "name": user.full_name or None,
                "email": user.email or None,
                "role": user.role,
                "groups": [group.name for group in user.groups],
                "company": user.company_name,
                "company_schema": user.company_schema,
            },
        )

    def _server(self) -> Check:
        try:
            info = self._require_client().system.info()
        except PermissionDeniedError:
            return Check(
                name="server",
                status=Status.OK,
                detail=f"version not shown: {self._require_user().username} cannot read the system information",
            )
        except OctoxLabsError as error:
            # Only informative: commands do not need it.
            return Check(
                name="server",
                status=Status.WARNING if self._require_settings().dev else Status.OK,
                detail=f"version not shown: could not read the system information ({describe(error).message})",
            )
        elasticsearch = info.elasticsearch_status
        data = {"version": info.version, "elasticsearch": elasticsearch}
        detail = f"Octox Labs {info.version}"
        if elasticsearch:
            detail += f", Elasticsearch {elasticsearch}"
        # An instance's Elasticsearch is its operators' concern; a development server's is the developer's, and
        # without it searches and discoveries fail. The server reports no state when it cannot reach Elasticsearch.
        if self._require_settings().dev and elasticsearch in (None, "red"):
            return Check(
                name="server",
                status=Status.WARNING,
                detail=detail if elasticsearch else f"{detail}, Elasticsearch not reachable",
                hint="Start the development server's Elasticsearch, or check its settings: inventory searches and "
                "discoveries need it.",
                data=data,
            )
        return Check(name="server", status=Status.OK, detail=detail, data=data)

    # Independent of the connection

    def _clock(self) -> Check:
        if self._server_date is None or self._answered_at is None:
            return _skipped("clock", "the API did not answer, so the server's time is not known")
        skew = (self._answered_at - self._server_date).total_seconds()
        if abs(skew) <= CLOCK_SKEW_WARNING:
            return Check(
                name="clock", status=Status.OK, detail="in step with the server's", data={"skew_seconds": skew}
            )
        return Check(
            name="clock",
            status=Status.WARNING,
            detail=f"this machine's clock is {_duration(abs(skew))} {'ahead of' if skew > 0 else 'behind'} the "
            "server's",
            hint="Set the clock right, with NTP: access tokens expire by the server's clock, so the CLI renews "
            "them too often or too late.",
            data={"skew_seconds": skew},
        )

    def _cli(self) -> Check:
        current = current_version()
        installation = detect_installation(prerelease=current.is_prerelease)
        detail = (
            f"{PACKAGE} {__version__}, SDK {octoxlabs.__version__}, Python {platform.python_version()}, "
            f"{_INSTALLED[installation.method]}"
        )
        data: dict[str, Any] = {
            "version": __version__,
            "sdk_version": octoxlabs.__version__,
            "python_version": platform.python_version(),
            "install_method": installation.method.value,
        }
        if env_flag(self._state.environ, ENV_NO_UPDATE_CHECK, default=False):
            return Check(name="cli", status=Status.OK, detail=f"{detail}; update check off", data=data)
        try:
            latest = latest_version(prerelease=current.is_prerelease, timeout=UPDATE_CHECK_TIMEOUT)
        except UpdateCheckError:
            return Check(name="cli", status=Status.OK, detail=f"{detail}; could not reach PyPI for updates", data=data)
        data["latest_version"] = str(latest)
        if latest > current:
            command = "octoxlabs upgrade" if installation.automatic else installation.shell_command
            return Check(
                name="cli",
                status=Status.WARNING,
                detail=f"{detail}; {latest} is available",
                hint=f"Upgrade with: {command}",
                data=data,
            )
        return Check(name="cli", status=Status.OK, detail=f"{detail}; up to date", data=data)

    def _token_cache(self) -> Check:
        settings = self._settings
        if settings is None:
            return _skipped("token_cache", "the settings are incomplete")
        if not settings.token_cache:
            return Check(
                name="token_cache",
                status=Status.OK,
                detail=f"off (--no-token-cache or {ENV_NO_TOKEN_CACHE}): every command exchanges the API token",
            )
        directory = default_directory(self._state.environ)
        data = {"directory": str(directory)}
        if not directory.exists():
            return Check(name="token_cache", status=Status.OK, detail=f"{directory}, made on first use", data=data)
        if not os.access(directory, os.W_OK | os.X_OK):
            return Check(
                name="token_cache",
                status=Status.WARNING,
                detail=f"{directory} is not writable: every command exchanges the API token",
                hint="Make it writable, or point XDG_CACHE_HOME at a directory that is.",
                data=data,
            )
        cached = sum(1 for _ in directory.glob("*.json"))
        return Check(
            name="token_cache",
            status=Status.OK,
            detail=f"{directory}, {cached} access token{'' if cached == 1 else 's'} cached",
            data=data | {"cached": cached},
        )

    # Helpers

    def _require_settings(self) -> Settings:
        if self._settings is None:
            raise RuntimeError("The configuration step has not passed")
        return self._settings

    def _require_client(self) -> OctoxLabs:
        if self._client is None:
            raise RuntimeError("The configuration step has not passed")
        return self._client

    def _require_user(self) -> CurrentUser:
        if self._user is None:
            raise RuntimeError("The token step has not passed")
        return self._user

    @property
    def _api_url(self) -> str:
        return self._require_client().base_url

    @property
    def _scheme(self) -> str:
        return urlsplit(self._api_url).scheme

    @property
    def _host(self) -> str:
        return urlsplit(self._api_url).hostname or ""

    @property
    def _port(self) -> int:
        parts = urlsplit(self._api_url)
        return parts.port or (_HTTPS_PORT if parts.scheme == "https" else _HTTP_PORT)

    @property
    def _verify_ssl(self) -> bool:
        return self._require_settings().verify_ssl

    @property
    def _connect_timeout(self) -> float:
        return self._require_settings().timeout or CONNECT_TIMEOUT

    def _proxy(self) -> str | None:
        """The proxy requests use for the API, from the environment, without its credentials."""
        proxies = get_environ_proxies(self._api_url)
        proxy = proxies.get(self._scheme) or proxies.get("all")
        if not proxy:
            return None
        if "://" not in proxy:
            proxy = f"http://{proxy}"
        host, port = _host_and_port(proxy)
        return f"{urlsplit(proxy).scheme}://{host}:{port}"

    def _tls_context(self) -> ssl.SSLContext:
        """A context that trusts what requests trusts: REQUESTS_CA_BUNDLE or CURL_CA_BUNDLE, else certifi's."""
        environ = self._state.environ
        bundle = env_value(environ, "REQUESTS_CA_BUNDLE") or env_value(environ, "CURL_CA_BUNDLE")
        if bundle and os.path.isdir(bundle):
            return ssl.create_default_context(capath=bundle)
        return ssl.create_default_context(cafile=bundle or DEFAULT_CA_BUNDLE_PATH)


_INSTALLED: Final = {
    InstallMethod.HOMEBREW: "installed with Homebrew",
    InstallMethod.PIPX: "installed with pipx",
    InstallMethod.UV: "installed with uv",
    InstallMethod.VIRTUALENV: "installed with pip in a virtual environment",
    InstallMethod.SOURCE: "installed from a source checkout",
    InstallMethod.OTHER: "installed with pip",
}


def exit_code(checks: list[Check]) -> ExitCode:
    """The exit code of the first failed step, or success."""
    return next((check.exit_code for check in checks if check.status is Status.FAILED), ExitCode.OK)


def _failed(name: str, detail: str, hint: str | None, code: ExitCode) -> Check:
    return Check(name=name, status=Status.FAILED, detail=detail, hint=hint, exit_code=code)


def _skipped(name: str, reason: str) -> Check:
    return Check(name=name, status=Status.SKIPPED, detail=f"skipped: {reason}")


def _host_and_port(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    return parts.hostname or "", parts.port or (_HTTPS_PORT if parts.scheme == "https" else _HTTP_PORT)


def _name(rdns: Any) -> str | None:
    """The organization, else the common name, of a certificate's issuer as :meth:`ssl.SSLSocket.getpeercert`
    gives it."""
    attributes = {key: value for rdn in rdns for key, value in rdn}
    return attributes.get("organizationName") or attributes.get("commonName")


def _http_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    # RFC 5322 dates with -0000 have no time zone: HTTP dates are in UTC
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _duration(seconds: float) -> str:
    if seconds < 120:
        return f"{seconds:.0f} s"
    if seconds < 7200:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.0f} h"
