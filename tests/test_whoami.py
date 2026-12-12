from __future__ import annotations

import json
from typing import Any

import pytest
import responses

from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured", "token_exchange")

ME_URL = f"{BASE_URL}/api/me"


def me(**changes: Any) -> dict[str, Any]:
    return {
        "id": 7,
        "username": "automation",
        "email": "automation@example.com",
        "first_name": "Build",
        "last_name": "Bot",
        "role": "normal",
        "is_company_admin": False,
        "is_ldap": False,
        "otp_enabled": False,
        "groups": [{"id": 3, "name": "Readers"}, {"id": 4, "name": "Responders"}],
        "permissions": ["adapters.view_connection", "discoveries.add_discovery"],
        "adapters": ["Active Directory", "CrowdStrike"],
        "all_adapters": False,
        "company_schema": "public",
        "company_name": "Example Corp",
        **changes,
    }


def test_json_lists_everything(mocked: responses.RequestsMock) -> None:
    mocked.get(ME_URL, json=me())

    result = run("whoami", "-o", "json")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {
        "url": BASE_URL,
        "id": 7,
        "username": "automation",
        "name": "Build Bot",
        "email": "automation@example.com",
        "role": "normal",
        "groups": ["Readers", "Responders"],
        "company": "Example Corp",
        "company_schema": "public",
        "is_company_admin": False,
        "is_ldap": False,
        "otp_enabled": False,
        "all_adapters": False,
        "adapters": ["Active Directory", "CrowdStrike"],
        "permissions": ["adapters.view_connection", "discoveries.add_discovery"],
    }


def test_a_table_counts_the_permissions(mocked: responses.RequestsMock) -> None:
    mocked.get(ME_URL, json=me())

    result = run("whoami", "-o", "table")

    assert result.exit_code == 0, result.stderr
    rows = {line.split(maxsplit=1)[0]: line.split(maxsplit=1)[1].strip() for line in result.stdout.splitlines()}
    assert rows["username"] == "automation"
    assert rows["groups"] == "Readers, Responders"
    assert rows["adapters"] == "Active Directory, CrowdStrike"
    assert rows["permissions"] == "2"
    assert rows["company"] == "Example Corp"
    assert "company_schema" not in rows
    assert "discoveries.add_discovery" not in result.stdout


def test_a_server_without_the_company_name_shows_no_company(mocked: responses.RequestsMock) -> None:
    mocked.get(ME_URL, json=me(company_name=None))

    table = run("whoami", "-o", "table")
    data = json.loads(run("whoami", "-o", "json").stdout)

    rows = {line.split(maxsplit=1)[0] for line in table.stdout.splitlines()}
    assert "company" not in rows
    assert "public" not in table.stdout
    assert (data["company"], data["company_schema"]) == (None, "public")


def test_a_table_says_all_adapters(mocked: responses.RequestsMock) -> None:
    mocked.get(ME_URL, json=me(role="admin", all_adapters=True, adapters=[]))

    result = run("whoami", "-o", "table")

    rows = {line.split(maxsplit=1)[0]: line.split(maxsplit=1)[1].strip() for line in result.stdout.splitlines()}
    assert rows["role"] == "admin"
    assert rows["adapters"] == "all"


def test_a_refused_token(mocked: responses.RequestsMock) -> None:
    mocked.get(ME_URL, status=401, json={"detail": "Given token not valid for any token type"})

    result = run("whoami")

    assert result.exit_code == ExitCode.AUTHENTICATION
    assert result.stdout == ""
