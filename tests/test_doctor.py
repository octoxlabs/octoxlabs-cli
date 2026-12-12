from __future__ import annotations

import json
import socket
import ssl
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import pytest
import requests
import responses
from packaging.version import Version
from requests.utils import DEFAULT_CA_BUNDLE_PATH

from octoxlabs_cli import doctor as doctor_module
from octoxlabs_cli.doctor import Doctor, Network, Status, _duration
from octoxlabs_cli.errors import ExitCode
from octoxlabs_cli.state import State
from octoxlabs_cli.updates import Installation, InstallMethod, UpdateCheckError
from tests.conftest import API_TOKEN, BASE_URL, INSTANCE_URL, PING_URL, TOKEN_URL, make_jwt, run

ME_URL = f"{BASE_URL}/api/me"
SYSTEM_URL = f"{BASE_URL}/configurations/system"
DEV_URL = "http://localhost:8000"
NOT_AFTER = "Jun  1 00:00:00 2099 GMT"
USER = "automation (Build Bot, automation@example.com)"

ME = {
    "id": 7,
    "username": "automation",
    "email": "automation@example.com",
    "first_name": "Build",
    "last_name": "Bot",
    "role": "normal",
    "is_company_admin": False,
    "is_ldap": False,
    "otp_enabled": False,
    "groups": [{"id": 3, "name": "Readers"}],
    "permissions": [],
    "adapters": [],
    "all_adapters": True,
    "company_schema": "public",
    "company_name": "Example Corp",
}
SYSTEM = {
    "system": {"name": "octo-1", "processor": "Xeon", "version": "6.10.11"},
    "elasticsearch": {"cluster_health": {"status": "green"}},
}


class FakeNetwork(Network):
    """A network where everything answers, unless a test says otherwise."""

    def __init__(self) -> None:
        self.resolve_error: Exception | None = None
        self.connect_error: Exception | None = None
        self.handshake_error: Exception | None = None
        self.certificate: dict[str, Any] = {
            "notAfter": NOT_AFTER,
            "issuer": ((("countryName", "US"),), (("organizationName", "Example CA"),)),
        }
        self.contexts: list[ssl.SSLContext] = []
        self.connected: list[tuple[str, int]] = []

    def resolve(self, host: str, port: int) -> list[str]:
        if self.resolve_error:
            raise self.resolve_error
        return ["192.0.2.10"]

    def connect(self, host: str, port: int, timeout: float) -> str:
        if self.connect_error:
            raise self.connect_error
        self.connected.append((host, port))
        return "192.0.2.10"

    def handshake(
        self, host: str, port: int, timeout: float, context: ssl.SSLContext
    ) -> tuple[dict[str, Any], str | None]:
        self.contexts.append(context)
        if self.handshake_error:
            raise self.handshake_error
        return self.certificate, "TLSv1.3"


@pytest.fixture(autouse=True)
def no_update_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_NO_UPDATE_CHECK", "true")


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> FakeNetwork:
    fake = FakeNetwork()
    monkeypatch.setattr(doctor_module, "Network", lambda: fake)
    return fake


def http_date(offset: timedelta = timedelta()) -> str:
    return format_datetime(datetime.now(UTC) + offset, usegmt=True)


def answer_ping(mocked: responses.RequestsMock, url: str = PING_URL, **headers: str) -> None:
    mocked.get(url, status=401, json={"detail": "Authentication credentials were not provided."}, headers=headers)


def healthy(
    mocked: responses.RequestsMock,
    *,
    me: dict[str, Any] | None = None,
    base: str = BASE_URL,
    system_status: int = 200,
    **system: Any,
) -> None:
    answer_ping(mocked, f"{base}/api/ping", Date=http_date())
    mocked.post(f"{base}/api/token/token", json={"access": make_jwt()}, status=201)
    mocked.get(f"{base}/api/me", json=ME | (me or {}))
    mocked.get(f"{base}/configurations/system", json=SYSTEM | system, status=system_status)


def doctor(*args: str) -> tuple[int, dict[str, Any]]:
    result = run(*args, "doctor", "-o", "json")
    report: dict[str, Any] = json.loads(result.stdout)
    return result.exit_code, report


def checks(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {check["check"]: check for check in report["checks"]}


def statuses(report: dict[str, Any]) -> dict[str, str]:
    return {check["check"]: check["status"] for check in report["checks"]}


# -- A working setup --------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("configured", "network")
def test_everything_works(mocked: responses.RequestsMock) -> None:
    healthy(mocked)

    code, report = doctor()

    assert code == 0
    assert report["ok"] is True
    assert set(statuses(report).values()) == {"ok"}
    found = checks(report)
    assert found["configuration"]["detail"] == (
        f"{INSTANCE_URL} (from OCTOXLABS_URL), token from OCTOXLABS_TOKEN, TLS verification on"
    )
    assert found["network"]["detail"].startswith("octox.test (192.0.2.10), port 443, connected in ")
    assert found["tls"]["detail"].startswith("trusted, TLSv1.3, issued by Example CA, expires 2099-06-01")
    assert found["api"]["detail"].startswith(f"{BASE_URL} answers in ")
    assert found["token"]["detail"].startswith("accepted, exchanged for an access token in ")
    assert found["user"]["detail"] == f"{USER}, role normal, groups: Readers, company Example Corp"
    assert found["server"]["detail"] == "Octox Labs 6.10.11, Elasticsearch green"
    assert found["clock"]["detail"] == "in step with the server's"
    assert found["cli"]["detail"].endswith("; update check off")
    assert found["token_cache"]["detail"].endswith("made on first use")
    assert found["user"]["data"] == {
        "username": "automation",
        "name": "Build Bot",
        "email": "automation@example.com",
        "role": "normal",
        "groups": ["Readers"],
        "company": "Example Corp",
        "company_schema": "public",
    }
    assert found["clock"]["hint"] is None


@pytest.mark.usefixtures("configured", "network")
def test_the_token_is_exchanged_afresh_and_never_shown(mocked: responses.RequestsMock, cache_dir: Path) -> None:
    run_dir = cache_dir
    run_dir.mkdir(parents=True, mode=0o700)
    (run_dir / f"{'a' * 64}.json").write_text("{}")
    healthy(mocked)

    result = run("doctor", "-o", "json")

    assert result.exit_code == 0
    assert API_TOKEN not in result.stdout + result.stderr
    assert checks(json.loads(result.stdout))["token_cache"]["detail"] == f"{cache_dir}, 1 access token cached"
    assert len(mocked.calls) == 4  # ping, token exchange, me, system: the cached access token is not used


@pytest.mark.usefixtures("configured", "network")
def test_as_a_table(mocked: responses.RequestsMock) -> None:
    healthy(mocked)

    result = run("doctor", "-o", "table")

    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    assert lines[0].startswith("✓  Configuration  ")
    assert any(line.startswith("✓  API token      accepted") for line in lines)
    assert lines[-1] == "✓ Everything works."


# -- Settings ---------------------------------------------------------------------------------------------------------


def test_missing_settings_skip_every_step_that_needs_them() -> None:
    code, report = doctor()

    assert code == ExitCode.CONFIGURATION
    assert report["ok"] is False
    found = checks(report)
    assert found["configuration"]["detail"] == "OCTOXLABS_URL and OCTOXLABS_TOKEN are not set"
    for name in ("network", "tls", "api", "token", "user", "server"):
        assert found[name] == {
            "check": name,
            "status": "skipped",
            "detail": "skipped: Configuration failed",
            "hint": None,
        }
    assert found["clock"]["status"] == "skipped"
    assert found["token_cache"]["detail"] == "skipped: the settings are incomplete"
    assert found["cli"]["status"] == "ok"


def test_a_url_the_sdk_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_URL", "ftp://octox.test")
    monkeypatch.setenv("OCTOXLABS_TOKEN", API_TOKEN)

    code, report = doctor()

    assert code == ExitCode.CONFIGURATION
    assert checks(report)["configuration"]["detail"].startswith("Invalid Octox Labs URL 'ftp://octox.test'")


@pytest.mark.usefixtures("network")
def test_plain_http_is_a_warning(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_URL", "http://octox.test")
    monkeypatch.setenv("OCTOXLABS_TOKEN", API_TOKEN)
    base = "http://octox.test/api"
    answer_ping(mocked, f"{base}/api/ping")
    mocked.post(f"{base}/api/token/token", json={"access": make_jwt()}, status=201)
    mocked.get(f"{base}/api/me", json=ME)
    mocked.get(f"{base}/configurations/system", json=SYSTEM)

    code, report = doctor()

    assert code == 0
    found = checks(report)
    assert found["configuration"]["status"] == "warning"
    assert found["configuration"]["detail"].endswith("; the API token travels unencrypted over http")
    assert found["configuration"]["hint"] == "Use the https:// address of the instance."
    assert found["tls"]["detail"] == "skipped: the URL is http://: the connection is not encrypted"
    assert found["clock"]["detail"] == "skipped: the API did not answer, so the server's time is not known"


@pytest.mark.usefixtures("network")
def test_warnings_as_a_table(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_URL", "http://octox.test")
    monkeypatch.setenv("OCTOXLABS_TOKEN", API_TOKEN)
    base = "http://octox.test/api"
    answer_ping(mocked, f"{base}/api/ping")
    mocked.post(f"{base}/api/token/token", json={"access": make_jwt()}, status=201)
    mocked.get(f"{base}/api/me", json=ME)
    mocked.get(f"{base}/configurations/system", json=SYSTEM)

    result = run("doctor", "-o", "table")

    assert result.exit_code == 0
    assert result.stdout.startswith("!  Configuration  ")
    assert "Hint: Use the" in result.stdout
    assert result.stdout.splitlines()[-1] == "! The CLI works, with 1 warning."


@pytest.mark.usefixtures("configured")
def test_plain_http_on_this_machine_is_fine(network: FakeNetwork) -> None:
    network.connect_error = ConnectionRefusedError()

    code, report = doctor("--url", "http://localhost:9000")

    assert code == ExitCode.CONNECTION
    found = checks(report)
    assert found["configuration"]["status"] == "ok"
    assert found["configuration"]["detail"] == "http://localhost:9000 (from --url), token from OCTOXLABS_TOKEN"
    assert found["network"]["detail"] == "localhost refused the connection on port 9000"


# -- Developer mode ---------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("network")
def test_developer_mode(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_DEV_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("OCTOXLABS_DEV_TOKEN", API_TOKEN)
    answer_ping(mocked, "http://127.0.0.1:8001/api/ping")
    mocked.post("http://127.0.0.1:8001/api/token/token", status=401, json={"detail": "Invalid token."})

    code, report = doctor("--dev")

    assert code == ExitCode.AUTHENTICATION
    found = checks(report)
    assert found["configuration"]["detail"] == (
        "http://127.0.0.1:8001 (from OCTOXLABS_DEV_URL), token from OCTOXLABS_DEV_TOKEN, developer mode"
    )
    assert found["token"]["hint"].startswith("Check OCTOXLABS_DEV_TOKEN: a development server has API tokens")
    assert found["user"]["detail"] == "skipped: API token failed"


@pytest.mark.usefixtures("configured")
def test_developer_mode_at_its_default_address(network: FakeNetwork, mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DEV_URL}/api/ping", body="<html></html>", content_type="text/html")

    code, report = doctor("--dev")

    assert code == ExitCode.CONFIGURATION
    found = checks(report)
    assert found["configuration"]["detail"] == (
        f"{DEV_URL} (from the default of --dev), token from OCTOXLABS_TOKEN, developer mode"
    )
    assert found["network"]["detail"].startswith("localhost (192.0.2.10), port 8000")
    assert found["api"]["hint"] == (
        f"Check OCTOXLABS_DEV_URL: a development server serves the API at its root, such as {DEV_URL}."
    )


@pytest.mark.usefixtures("configured")
def test_developer_mode_without_a_development_server(network: FakeNetwork) -> None:
    network.connect_error = ConnectionRefusedError()

    code, report = doctor("--dev")

    assert code == ExitCode.CONNECTION
    assert checks(report)["network"]["hint"] == (
        "Start the backend's development server, or set OCTOXLABS_DEV_URL to where it listens."
    )


# -- The network ------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("configured")
def test_a_name_that_does_not_resolve(network: FakeNetwork) -> None:
    network.resolve_error = socket.gaierror(8, "nodename nor servname provided, or not known")

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    network_check = checks(report)["network"]
    assert network_check["detail"] == "Could not resolve octox.test: nodename nor servname provided, or not known"
    assert network_check["hint"] == "Check the host name in the URL, and this machine's DNS."
    assert checks(report)["tls"]["detail"] == "skipped: Network failed"


@pytest.mark.usefixtures("configured")
def test_a_port_that_does_not_answer(network: FakeNetwork) -> None:
    network.connect_error = TimeoutError()

    code, report = doctor("--timeout", "2.5")

    assert code == ExitCode.CONNECTION
    network_check = checks(report)["network"]
    assert network_check["detail"] == "octox.test:443 did not accept a connection within 2.5 s"
    assert network_check["hint"] == (
        "A firewall may be dropping it: ask for port 443 of octox.test to be opened to this machine."
    )


@pytest.mark.usefixtures("configured")
def test_another_connection_error(network: FakeNetwork) -> None:
    network.connect_error = OSError(65, "No route to host")

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    assert checks(report)["network"]["detail"] == "Could not connect to octox.test:443: No route to host"


@pytest.mark.usefixtures("configured")
def test_through_a_proxy(
    network: FakeNetwork, mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://user:secret@proxy.example:3128")
    healthy(mocked)

    code, report = doctor()

    assert code == 0
    found = checks(report)
    assert found["network"]["detail"].startswith("through the proxy http://proxy.example:3128 (192.0.2.10)")
    assert found["network"]["data"]["proxy"] == "http://proxy.example:3128"
    assert network.connected == [("proxy.example", 3128)]
    assert found["tls"]["detail"] == "skipped: the connection goes through a proxy; the API step checks it"
    assert "secret" not in json.dumps(report)


@pytest.mark.usefixtures("configured")
def test_a_proxy_that_does_not_resolve(network: FakeNetwork, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "proxy.example:3128")
    network.resolve_error = socket.gaierror(8, "not known")

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    assert checks(report)["network"]["detail"] == "Could not resolve proxy.example: not known"
    assert checks(report)["network"]["hint"] == "Check the proxy in HTTPS_PROXY or HTTP_PROXY."


@pytest.mark.usefixtures("configured")
def test_a_proxy_that_does_not_answer(network: FakeNetwork, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "https://proxy.example")
    network.connect_error = OSError("unreachable")

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    assert checks(report)["network"]["detail"] == (
        "Could not connect to the proxy https://proxy.example:443: unreachable"
    )


# -- TLS --------------------------------------------------------------------------------------------------------------


def certificate_error(reason: str) -> ssl.SSLCertVerificationError:
    error = ssl.SSLCertVerificationError(1, f"[SSL: CERTIFICATE_VERIFY_FAILED] {reason}")
    error.verify_message = reason
    return error


@pytest.mark.usefixtures("configured")
def test_an_untrusted_certificate(network: FakeNetwork) -> None:
    network.handshake_error = certificate_error("self-signed certificate")

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    tls = checks(report)["tls"]
    assert tls["detail"] == "The certificate of octox.test is not trusted: self-signed certificate"
    assert "OCTOXLABS_VERIFY_SSL=false" in tls["hint"]
    assert checks(report)["api"]["detail"] == "skipped: TLS failed"


@pytest.mark.usefixtures("configured")
def test_an_untrusted_certificate_without_verification(
    network: FakeNetwork, mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOXLABS_VERIFY_SSL", "false")
    error = ssl.SSLCertVerificationError(1, "certificate verify failed")
    network.handshake_error = error
    healthy(mocked)

    code, report = doctor()

    assert code == 0
    tls = checks(report)["tls"]
    assert tls["detail"] == "certificate not trusted (certificate verify failed); verification is off"
    assert tls["data"] == {"trusted": False}
    assert checks(report)["configuration"]["detail"].endswith("TLS verification off")


@pytest.mark.usefixtures("configured")
def test_a_failed_handshake(network: FakeNetwork) -> None:
    network.handshake_error = ssl.SSLError(1, "wrong version number")

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    assert checks(report)["tls"]["hint"] == "Check that port 443 serves HTTPS."


@pytest.mark.usefixtures("configured")
def test_a_connection_lost_during_the_handshake(network: FakeNetwork) -> None:
    network.handshake_error = ConnectionResetError(54, "Connection reset by peer")

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    assert checks(report)["tls"]["detail"] == "Could not connect to octox.test: Connection reset by peer"


@pytest.mark.usefixtures("configured")
def test_a_certificate_that_expires_soon(network: FakeNetwork, mocked: responses.RequestsMock) -> None:
    expires = datetime.now(UTC) + timedelta(days=10, hours=12)
    network.certificate = {"notAfter": expires.strftime("%b %d %H:%M:%S %Y GMT")}
    healthy(mocked)

    code, report = doctor()

    assert code == 0
    tls = checks(report)["tls"]
    assert tls["status"] == "warning"
    assert tls["detail"] == f"trusted, TLSv1.3, expires {expires:%Y-%m-%d} (in 10 days)"
    assert tls["hint"] == "Renew the instance's certificate: commands fail once it has expired."


@pytest.mark.usefixtures("configured")
def test_the_ca_bundle_requests_trusts(
    network: FakeNetwork, mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(tmp_path))
    network.handshake_error = ssl.SSLError(1, "stop here")
    doctor()
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", DEFAULT_CA_BUNDLE_PATH)
    doctor()

    assert len(network.contexts) == 2
    assert all(context.verify_mode is ssl.CERT_REQUIRED for context in network.contexts)


# -- The API ----------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("configured", "network")
def test_a_web_page_instead_of_the_api(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, body="<html></html>", content_type="text/html; charset=utf-8")

    code, report = doctor()

    assert code == ExitCode.CONFIGURATION
    api = checks(report)["api"]
    assert api["detail"] == f"{BASE_URL} answers with a web page, not the Octox Labs API"
    assert api["hint"].startswith("Set OCTOXLABS_URL to the address of the web interface")
    assert checks(report)["token"]["detail"] == "skipped: API failed"


@pytest.mark.usefixtures("configured", "network")
def test_an_empty_answer(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, body="", content_type="")

    code, report = doctor()

    assert code == ExitCode.CONFIGURATION
    assert checks(report)["api"]["detail"] == f"{BASE_URL} answers with an empty answer, not the Octox Labs API"


@pytest.mark.usefixtures("configured", "network")
def test_no_api_at_the_address(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, status=404, json={"detail": "Not found."})

    code, report = doctor()

    assert code == ExitCode.CONFIGURATION
    assert checks(report)["api"]["detail"] == f"There is no Octox Labs API at {BASE_URL} (HTTP 404)"


@pytest.mark.usefixtures("configured", "network")
def test_a_failing_server(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, status=502, body="Bad Gateway", content_type="text/html")

    code, report = doctor()

    assert code == ExitCode.SERVER_ERROR
    assert checks(report)["api"]["detail"] == f"{BASE_URL} answered 502 Bad Gateway"


@pytest.mark.usefixtures("configured", "network")
def test_a_connection_error_on_the_api(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, body=requests.ConnectionError(ConnectionResetError(54, "Connection reset by peer")))

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    assert checks(report)["api"]["detail"] == "Could not connect to octox.test: Connection reset by peer"


@pytest.mark.usefixtures("configured", "network")
def test_an_api_that_does_not_answer_in_time(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, body=requests.ReadTimeout("read timed out"))

    code, report = doctor()

    assert code == ExitCode.CONNECTION
    assert checks(report)["api"]["detail"] == "octox.test did not respond in time"


# -- The token, the user and the server -------------------------------------------------------------------------------


@pytest.mark.usefixtures("configured", "network")
def test_a_refused_token(mocked: responses.RequestsMock) -> None:
    answer_ping(mocked)
    mocked.post(TOKEN_URL, status=401, json={"detail": "Invalid token."})

    code, report = doctor()

    assert code == ExitCode.AUTHENTICATION
    token = checks(report)["token"]
    assert token["detail"] == "The server refused the API token"
    assert token["hint"].startswith("Check OCTOXLABS_TOKEN. Tokens expire")
    assert checks(report)["server"]["detail"] == "skipped: API token failed"


@pytest.mark.usefixtures("configured", "network")
def test_a_token_exchange_that_fails_otherwise(mocked: responses.RequestsMock) -> None:
    answer_ping(mocked)
    mocked.post(TOKEN_URL, status=429, json={"detail": "Request was throttled."})

    code, report = doctor()

    assert code == ExitCode.RATE_LIMITED
    assert checks(report)["token"]["hint"] == "Wait a minute and try again."


@pytest.mark.usefixtures("configured", "network")
def test_an_auditor_who_administers_companies(mocked: responses.RequestsMock) -> None:
    healthy(mocked, me={"role": "auditor", "groups": [], "is_company_admin": True})

    _, report = doctor()

    assert checks(report)["user"]["detail"] == (
        f"{USER}, role auditor, groups: none, company Example Corp, company admin, can read, not change"
    )


@pytest.mark.usefixtures("configured", "network")
def test_a_user_without_a_role(mocked: responses.RequestsMock) -> None:
    healthy(mocked, me={"role": None})

    _, report = doctor()

    assert checks(report)["user"]["detail"] == f"{USER}, no role, groups: Readers, company Example Corp"


@pytest.mark.usefixtures("configured", "network")
def test_a_server_without_the_company_name(mocked: responses.RequestsMock) -> None:
    healthy(mocked, me={"company_name": None})

    _, report = doctor()

    user = checks(report)["user"]
    assert user["detail"] == f"{USER}, role normal, groups: Readers"
    assert (user["data"]["company"], user["data"]["company_schema"]) == (None, "public")


@pytest.mark.parametrize(
    ("changes", "detail", "name"),
    [
        (
            {"first_name": "", "last_name": "", "email": ""},
            "automation, role normal, groups: Readers, company Example Corp",
            None,
        ),
        (
            {"first_name": "", "last_name": ""},
            "automation (automation@example.com), role normal, groups: Readers, company Example Corp",
            None,
        ),
        (
            {"last_name": "", "email": ""},
            "automation (Build), role normal, groups: Readers, company Example Corp",
            "Build",
        ),
    ],
)
@pytest.mark.usefixtures("configured", "network")
def test_a_user_without_a_name_or_an_email(
    mocked: responses.RequestsMock, changes: dict[str, str], detail: str, name: str | None
) -> None:
    healthy(mocked, me=changes)

    _, report = doctor()

    user = checks(report)["user"]
    assert user["detail"] == detail
    assert user["data"]["name"] == name


@pytest.mark.usefixtures("configured", "network")
def test_a_user_who_cannot_read_the_system_information(mocked: responses.RequestsMock) -> None:
    answer_ping(mocked)
    mocked.post(TOKEN_URL, json={"access": make_jwt()}, status=201)
    mocked.get(ME_URL, json=ME)
    mocked.get(SYSTEM_URL, status=403, json={"detail": "You do not have permission to perform this action."})

    code, report = doctor()

    assert code == 0
    assert checks(report)["server"]["detail"] == ("version not shown: automation cannot read the system information")


@pytest.mark.usefixtures("configured", "network")
def test_system_information_that_fails(mocked: responses.RequestsMock) -> None:
    healthy(mocked, system_status=500)

    code, report = doctor()

    assert code == 0
    server = checks(report)["server"]
    assert server["status"] == "ok"
    assert server["detail"].startswith("version not shown: could not read the system information (")


@pytest.mark.usefixtures("configured", "network")
def test_a_red_elasticsearch(mocked: responses.RequestsMock) -> None:
    healthy(mocked, elasticsearch={"cluster_health": {"status": "red"}})

    _, report = doctor()

    server = checks(report)["server"]
    assert server["status"] == "ok"
    assert server["detail"] == "Octox Labs 6.10.11, Elasticsearch red"
    assert server["hint"] is None


@pytest.mark.usefixtures("configured", "network")
def test_a_server_that_does_not_report_elasticsearch(mocked: responses.RequestsMock) -> None:
    healthy(mocked, elasticsearch={})

    _, report = doctor()

    assert checks(report)["server"]["detail"] == "Octox Labs 6.10.11"


DEV_SETUP = {"OCTOXLABS_DEV_URL": "http://127.0.0.1:8001", "OCTOXLABS_DEV_TOKEN": API_TOKEN}


@pytest.mark.parametrize(
    ("elasticsearch", "detail"),
    [
        ({"cluster_health": {"status": "red"}}, "Octox Labs 6.10.11, Elasticsearch red"),
        ({"cluster_health": {}}, "Octox Labs 6.10.11, Elasticsearch not reachable"),
    ],
)
@pytest.mark.usefixtures("network")
def test_a_development_server_needs_its_elasticsearch(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch, elasticsearch: dict[str, Any], detail: str
) -> None:
    for name, value in DEV_SETUP.items():
        monkeypatch.setenv(name, value)
    healthy(mocked, base="http://127.0.0.1:8001", elasticsearch=elasticsearch)

    code, report = doctor("--dev")

    assert code == 0
    server = checks(report)["server"]
    assert server["status"] == "warning"
    assert server["detail"] == detail
    assert server["hint"].startswith("Start the development server's Elasticsearch")


@pytest.mark.usefixtures("network")
def test_a_development_server_with_a_healthy_elasticsearch(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in DEV_SETUP.items():
        monkeypatch.setenv(name, value)
    healthy(mocked, base="http://127.0.0.1:8001", elasticsearch={"cluster_health": {"status": "yellow"}})

    code, report = doctor("--dev")

    assert code == 0
    assert checks(report)["server"] == {
        "check": "server",
        "status": "ok",
        "detail": "Octox Labs 6.10.11, Elasticsearch yellow",
        "hint": None,
        "data": {"version": "6.10.11", "elasticsearch": "yellow"},
    }


@pytest.mark.usefixtures("network")
def test_a_development_server_without_system_information(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in DEV_SETUP.items():
        monkeypatch.setenv(name, value)
    healthy(mocked, base="http://127.0.0.1:8001", system_status=500)

    code, report = doctor("--dev")

    assert code == 0
    assert checks(report)["server"]["status"] == "warning"


# -- The clock --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("offset", "detail"),
    [
        (timedelta(minutes=5), "this machine's clock is 5 min behind the server's"),
        (timedelta(minutes=-30), "this machine's clock is 30 min ahead of the server's"),
    ],
)
@pytest.mark.usefixtures("configured", "network")
def test_a_clock_that_is_off(mocked: responses.RequestsMock, offset: timedelta, detail: str) -> None:
    answer_ping(mocked, Date=http_date(offset))
    mocked.post(TOKEN_URL, json={"access": make_jwt()}, status=201)
    mocked.get(ME_URL, json=ME)
    mocked.get(SYSTEM_URL, json=SYSTEM)

    code, report = doctor()

    assert code == 0
    clock = checks(report)["clock"]
    assert clock["status"] == "warning"
    assert clock["detail"] == detail
    assert clock["hint"].startswith("Set the clock right, with NTP")


@pytest.mark.parametrize(
    ("date", "status"),
    [
        ("not a date", "skipped"),
        # without a time zone: read as UTC, as HTTP dates are. The date is made when the test runs, not when the tests
        # are collected, which can be minutes earlier.
        (None, "ok"),
    ],
)
@pytest.mark.usefixtures("configured", "network")
def test_server_dates_without_a_time_zone_or_unreadable(
    mocked: responses.RequestsMock, date: str | None, status: str
) -> None:
    date = date or format_datetime(datetime.now(UTC).replace(tzinfo=None))
    mocked.get(PING_URL, status=404, json={}, headers={"Date": date})

    _, report = doctor()

    assert checks(report)["clock"]["status"] == status


def test_durations() -> None:
    assert [_duration(seconds) for seconds in (61, 600, 4 * 3600)] == ["61 s", "10 min", "4 h"]


# -- The CLI and its token cache --------------------------------------------------------------------------------------


@pytest.fixture
def pypi(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("OCTOXLABS_NO_UPDATE_CHECK")
    monkeypatch.setattr(doctor_module, "current_version", lambda: Version("1.0.0"))

    def answer(latest: str | Exception, *, automatic: bool = True) -> None:
        def latest_version(*, prerelease: bool, timeout: float) -> Version:
            if isinstance(latest, Exception):
                raise latest
            return Version(latest)

        installation = Installation(
            method=InstallMethod.PIPX if automatic else InstallMethod.OTHER,
            command=("pipx", "upgrade", "octoxlabs-cli") if automatic else ("python", "-m", "pip", "install", "-U"),
            automatic=automatic,
        )
        monkeypatch.setattr(doctor_module, "latest_version", latest_version)
        monkeypatch.setattr(doctor_module, "detect_installation", lambda *, prerelease: installation)

    return answer


def cli_check() -> dict[str, Any]:
    return checks(doctor()[1])["cli"]


def test_the_cli_is_up_to_date(pypi: Any) -> None:
    pypi("1.0.0")

    check = cli_check()

    assert check["status"] == "ok"
    assert check["detail"].endswith(", installed with pipx; up to date")
    assert check["data"]["latest_version"] == "1.0.0"


def test_a_new_version_of_the_cli(pypi: Any) -> None:
    pypi("1.1.0")

    check = cli_check()

    assert check["status"] == "warning"
    assert check["detail"].endswith("; 1.1.0 is available")
    assert check["hint"] == "Upgrade with: octoxlabs upgrade"


def test_a_new_version_of_a_cli_it_cannot_upgrade(pypi: Any) -> None:
    pypi("1.1.0", automatic=False)

    assert cli_check()["hint"] == "Upgrade with: python -m pip install -U"


def test_pypi_cannot_be_reached(pypi: Any) -> None:
    pypi(UpdateCheckError("offline"))

    assert cli_check()["detail"].endswith("; could not reach PyPI for updates")


@pytest.mark.usefixtures("configured")
def test_the_token_cache_turned_off(network: FakeNetwork) -> None:
    network.resolve_error = socket.gaierror(8, "not known")

    _, report = doctor("--no-token-cache")

    assert checks(report)["token_cache"]["detail"] == (
        "off (--no-token-cache or OCTOXLABS_NO_TOKEN_CACHE): every command exchanges the API token"
    )


@pytest.mark.usefixtures("configured")
def test_a_token_cache_it_cannot_write(network: FakeNetwork, cache_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    network.resolve_error = socket.gaierror(8, "not known")
    cache_dir.mkdir(parents=True)
    monkeypatch.setattr("octoxlabs_cli.doctor.os.access", lambda path, mode: False)

    _, report = doctor()

    cache = checks(report)["token_cache"]
    assert cache["status"] == "warning"
    assert cache["detail"] == f"{cache_dir} is not writable: every command exchanges the API token"


@pytest.mark.usefixtures("configured")
def test_several_cached_tokens(network: FakeNetwork, cache_dir: Path) -> None:
    network.resolve_error = socket.gaierror(8, "not known")
    cache_dir.mkdir(parents=True)
    for key in "ab":
        (cache_dir / f"{key * 64}.json").write_text("{}")

    _, report = doctor()

    assert checks(report)["token_cache"]["detail"] == f"{cache_dir}, 2 access tokens cached"


# -- The report -------------------------------------------------------------------------------------------------------


def test_a_failure_as_a_table() -> None:
    result = run("doctor", "-o", "table")

    assert result.exit_code == ExitCode.CONFIGURATION
    assert "Hint: Set OCTOXLABS_URL" in result.stdout
    assert "-  Network        skipped: Configuration failed" in result.stdout
    assert result.stdout.splitlines()[-1] == "✗ Configuration failed: fix it, then run octoxlabs doctor again."


def test_steps_need_the_ones_before_them() -> None:
    steps = Doctor(State(environ={}))
    for step in (steps._require_settings, steps._require_client, steps._require_user):
        with pytest.raises(RuntimeError):
            step()


def test_records_leave_out_empty_data() -> None:
    check = doctor_module.Check(name="clock", status=Status.SKIPPED, detail="skipped")
    assert check.record() == {"check": "clock", "status": "skipped", "detail": "skipped", "hint": None}


def test_doctor_and_its_kin_have_their_own_panel() -> None:
    result = run("--help")

    assert result.exit_code == 0
    panel = result.stdout.split("Setup", 1)[1]
    for command in ("doctor", "ping", "whoami", "upgrade"):
        assert f" {command} " in panel


def test_the_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The socket operations, against a listener on this machine."""
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    network = Network()
    try:
        assert "127.0.0.1" in network.resolve("127.0.0.1", port)
        assert network.connect("127.0.0.1", port, 2) == "127.0.0.1"
        context = ssl.create_default_context()
        with pytest.raises((ssl.SSLError, OSError)):
            network.handshake("127.0.0.1", port, 0.5, context)
    finally:
        server.close()


def test_a_completed_handshake(monkeypatch: pytest.MonkeyPatch) -> None:
    """What a handshake returns; the TLS itself is the standard library's."""

    class Connection:
        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def getpeercert(self) -> dict[str, Any]:
            return {"notAfter": NOT_AFTER}

        def version(self) -> str:
            return "TLSv1.3"

    class Context:
        def wrap_socket(self, connection: Connection, *, server_hostname: str) -> Connection:
            assert server_hostname == "octox.test"
            return connection

    monkeypatch.setattr(socket, "create_connection", lambda address, timeout: Connection())

    certificate, version = Network().handshake("octox.test", 443, 1, Context())  # type: ignore[arg-type]

    assert (certificate, version) == ({"notAfter": NOT_AFTER}, "TLSv1.3")
