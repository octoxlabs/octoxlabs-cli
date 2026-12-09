from __future__ import annotations

import json
from typing import Any

import pytest
import responses

from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


URL = f"{BASE_URL}/assets/columns"
SAVED = {"columns": ["Hostname", "OS.Type"], "certificate_inv_columns": ["Name", "ExpiryDate"]}


def sent(call: Any) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(call.request.body)
    return body


def test_get(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json=SAVED)

    result = run("certificates", "columns", "get")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"inventory": "certificates", "columns": ["Name", "ExpiryDate"]}


def test_set_replaces_the_columns_in_order(mocked: responses.RequestsMock) -> None:
    saved = mocked.patch(URL, json={"columns": ["OS.Type", "Hostname", "LastSeen"]})

    result = run("devices", "columns", "set", "OS.Type, Hostname", "LastSeen", "Hostname", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(saved.calls[0]) == {"columns": ["OS.Type", "Hostname", "LastSeen"]}
    assert result.stdout == "Columns: OS.Type, Hostname, LastSeen\n"


def test_set_names_the_fields_list_when_the_server_refuses_a_field(mocked: responses.RequestsMock) -> None:
    mocked.patch(URL, status=400, json={"columns": "Invalid columns: Nope"})

    result = run("devices", "columns", "set", "Nope")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "Invalid columns: Nope" in result.stderr
    assert "octoxlabs devices fields" in result.stderr


def test_add_appends_new_columns(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json=SAVED)
    saved = mocked.patch(URL, json={"columns": ["Hostname", "OS.Type", "LastSeen"]})

    result = run("devices", "columns", "add", "Hostname,LastSeen", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(saved.calls[0]) == {"columns": ["Hostname", "OS.Type", "LastSeen"]}
    assert result.stdout == "Added LastSeen\n"


def test_add_changes_nothing_when_the_columns_are_there(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json=SAVED)

    result = run("devices", "columns", "add", "Hostname", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "The columns are already there\n"


def test_remove(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json=SAVED)
    saved = mocked.patch(URL, json={"columns": ["Hostname"]})

    result = run("devices", "columns", "remove", "OS.Type", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(saved.calls[0]) == {"columns": ["Hostname"]}
    assert result.stdout == "Removed OS.Type\n"


@pytest.mark.parametrize(("fields", "verb"), [(["Nope"], "is"), (["Nope", "Gone"], "are")])
def test_remove_refuses_a_field_that_is_not_a_column(
    mocked: responses.RequestsMock, fields: list[str], verb: str
) -> None:
    mocked.get(URL, json=SAVED)

    result = run("devices", "columns", "remove", *fields)

    assert result.exit_code == ExitCode.USAGE
    assert f"{', '.join(fields)} {verb} not among the columns: Hostname, OS.Type" in " ".join(
        result.stderr.replace("│", " ").split()
    )


def test_remove_keeps_a_column(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json=SAVED)

    result = run("devices", "columns", "remove", "Hostname", "OS.Type")

    assert result.exit_code == ExitCode.USAGE
    assert "At least one column must stay" in result.stderr


def test_reset_the_device_columns(mocked: responses.RequestsMock) -> None:
    mocked.delete(URL, json={"columns": ["Hostname", "IpAddresses"]})

    result = run("devices", "columns", "reset", "--yes")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"inventory": "devices", "columns": ["Hostname", "IpAddresses"]}


def test_reset_needs_a_confirmation_without_a_terminal() -> None:
    result = run("devices", "columns", "reset")

    assert result.exit_code == ExitCode.USAGE
    assert "--yes" in result.stderr


def test_reset_another_inventorys_columns(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json=SAVED)
    mocked.delete(URL, json=SAVED | {"certificate_inv_columns": ["Name"]})

    result = run("certificates", "columns", "reset", "--yes")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"inventory": "certificates", "columns": ["Name"]}


def test_reset_on_a_server_that_resets_only_devices(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json=SAVED)
    mocked.delete(URL, json={"columns": ["Hostname"]})
    mocked.patch(URL, json=SAVED)

    result = run("certificates", "columns", "reset", "--yes")

    assert result.exit_code == ExitCode.ERROR
    assert "resets only the devices columns, not the certificates ones" in result.stderr
    assert "octoxlabs certificates columns set" in result.stderr
