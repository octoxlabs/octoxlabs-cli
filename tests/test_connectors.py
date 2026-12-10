from __future__ import annotations

import json
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

URL = f"{BASE_URL}/connectors/connectors"
TOKEN = "ctk_live_9f8e7d6c5b4a"


def connector(**extra: Any) -> dict[str, Any]:
    return {
        "id": 2,
        "name": "dmz",
        "url": "https://connector.example.com",
        "token": TOKEN,
        "https_proxy": None,
        "https_proxy_username": None,
        "https_proxy_password": None,
        "is_constant": False,
        "connection_count": 3,
        "last_check": True,
        **extra,
    }


def body_of(mocked: responses.RequestsMock, method: str) -> Any:
    call = next(call for call in reversed(mocked.calls) if call.request.method == method)
    body = call.request.body
    assert isinstance(body, (str, bytes))
    return json.loads(body)


@pytest.mark.usefixtures("token_exchange")
def test_list_never_shows_the_token(mocked: responses.RequestsMock) -> None:
    mocked.get(
        URL,
        json={
            "count": 1,
            "results": [connector(), connector(id=1, name="Default", is_constant=True, last_check=None)],
        },
        match=[matchers.query_string_matcher("search=d&page=1&size=20")],
    )

    result = run("connectors", "list", "-s", "d")

    assert result.exit_code == 0, result.stderr
    assert TOKEN not in result.stdout
    assert json.loads(result.stdout)[0] == {
        "id": 2,
        "name": "dmz",
        "url": "https://connector.example.com",
        "connections": 3,
        "last_check": "passed",
        "proxy": None,
        "proxy_username": None,
        "proxy_password_set": False,
        "built_in": False,
    }


@pytest.mark.usefixtures("token_exchange")
def test_get(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/2", json=connector(last_check=False, https_proxy_password="**********"))

    data = json.loads(run("connectors", "get", "2").stdout)

    assert (data["last_check"], data["proxy_password_set"]) == ("failed", True)


@pytest.mark.usefixtures("token_exchange")
def test_create_reads_the_token_from_standard_input(mocked: responses.RequestsMock) -> None:
    mocked.post(URL, status=201, json=connector())

    result = run(
        "connectors", "create", "-n", "dmz", "--url", "https://connector.example.com", "--proxy", "http://p:3128",
        "--proxy-username", "u", "--token-stdin",
        stdin=f"{TOKEN}\n",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    body = body_of(mocked, "POST")
    assert (body["token"], body["https_proxy"], body["https_proxy_username"]) == (TOKEN, "http://p:3128", "u")
    assert TOKEN not in result.stdout
    assert "Added connector 2. Check it with: octoxlabs connectors test 2" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_create_asks_for_both_secrets_at_a_terminal(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.post(URL, status=201, json=connector())

    result = run(
        "connectors", "create", "-n", "dmz", "--url", "https://c", "--token-stdin", "--proxy-password-stdin",
        stdin="t\nt\npp\npp\n",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    body = body_of(mocked, "POST")
    assert (body["token"], body["https_proxy_password"]) == ("t", "pp")


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "a connector needs its token"),
        (["--token-stdin", "--proxy-password-stdin"], "standard input holds one secret"),
    ],
)
def test_create_usage_errors(args: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("connectors", "create", "-n", "x", "--url", "https://c", *args, stdin="t")

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_update_sends_only_what_is_given(mocked: responses.RequestsMock) -> None:
    mocked.patch(
        f"{URL}/2",
        json=connector(name="dmz-2"),
        match=[matchers.json_params_matcher({"name": "dmz-2", "token": "new", "https_proxy": "http://p"})],
    )

    result = run("connectors", "update", "2", "-n", "dmz-2", "--proxy", "http://p", "--token-stdin", stdin="new")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["name"] == "dmz-2"


@pytest.mark.usefixtures("token_exchange")
def test_update_removes_the_proxy(mocked: responses.RequestsMock) -> None:
    mocked.patch(
        f"{URL}/2",
        json=connector(),
        match=[
            matchers.json_params_matcher(
                {"https_proxy": None, "https_proxy_username": None, "https_proxy_password": None}
            )
        ],
    )

    result = run("connectors", "update", "2", "--no-proxy")

    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "give at least one thing to change"),
        (["--no-proxy", "--proxy", "http://p"], "--no-proxy removes the proxy"),
    ],
)
def test_update_usage_errors(args: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("connectors", "update", "2", *args)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_test(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{BASE_URL}/connectors/test/2", json={"version": "6.11.0"})

    result = run("connectors", "test", "2", "-o", "table")

    assert (result.exit_code, result.stdout) == (0, "Connector 2 answered\n")


@pytest.mark.usefixtures("token_exchange")
def test_a_connector_that_does_not_answer(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{BASE_URL}/connectors/test/2", status=400, json={"detail": "Failed to resolve 'c.invalid'"})

    result = run("connectors", "test", "2")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "Connector 2 did not answer: Failed to resolve 'c.invalid'" in result.stderr
    assert "octoxlabs connectors get 2" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/2", json=connector())
    mocked.delete(f"{URL}/2", status=204)
    mocked.get(f"{URL}/2", json=connector())

    deleted = run("connectors", "delete", "2", "--yes")
    asked = run("connectors", "delete", "2")

    assert json.loads(deleted.stdout) == {"deleted": [2]}
    assert asked.exit_code == ExitCode.USAGE
    assert "Deleting a connector needs a confirmation" in asked.stderr


@pytest.mark.usefixtures("token_exchange")
def test_the_installations_own_connector_cannot_be_deleted(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/1", json=connector(id=1, name="Default", is_constant=True, connection_count=0))

    result = run("connectors", "delete", "1", "--yes")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "is the installation's own and cannot be deleted" in result.stderr
