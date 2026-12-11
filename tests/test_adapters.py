from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")
KEYTAB = b"\x05\x02key"


@pytest.fixture(autouse=True)
def signed_in(request: pytest.FixtureRequest) -> None:
    """Every test but a usage error signs in first."""
    if "usage" not in request.node.name and "needs_one" not in request.node.name:
        request.getfixturevalue("token_exchange")


ADAPTERS_URL = f"{BASE_URL}/adapters/adapters"
OPTIONS_URL = f"{BASE_URL}/adapters/options/16"
CONNECTIONS_URL = f"{BASE_URL}/adapters/connections"
CONNECTION_URL = f"{CONNECTIONS_URL}/5"
TEST_URL = f"{BASE_URL}/adapters/connections-test"

ADAPTER = {"id": 16, "name": "Active Directory", "slug": "active-directory", "status": 1, "connection_count": 2,
           "categories": ["device", "user"], "groups": ["iam"]}  # fmt: skip
SCHEMA: list[dict[str, Any]] = [
    {"name": "host", "label": "Host", "input_type": "char", "rules": "required"},
    {"name": "port", "label": "Port", "input_type": "int", "default": 636},
    {"name": "keytab", "label": "Keytab", "input_type": "file", "advanced": True},
    {"name": "notes", "label": "Notes", "input_type": "text"},
    {"name": "password", "label": "Password", "input_type": "char", "is_sensitive": True, "rules": "required"},
    {"name": "token", "label": "Token", "input_type": "char", "is_sensitive": True},
]


def connection(**extra: Any) -> dict[str, Any]:
    return {
        "id": 5,
        "name": "dc01",
        "description": "",
        "adapter": 16,
        "adapter_slug": "active-directory",
        "adapter_name": "Active Directory",
        "connector": 1,
        "connector_name": "Default",
        "enabled": True,
        "status": True,
        "created_at": "2026-12-01T10:00:00+03:00",
        "option_connections": [
            {"name": "host", "typed_value": "dc01", "is_sensitive": False},
            {"name": "port", "typed_value": 636, "is_sensitive": False},
            {"name": "keytab", "typed_value": None, "is_sensitive": False},
            {"name": "notes", "typed_value": None, "is_sensitive": False},
            {"name": "password", "typed_value": "**********", "is_sensitive": True},
            {"name": "token", "typed_value": None, "is_sensitive": True},
        ],
        **extra,
    }


def body_of(mocked: responses.RequestsMock, method: str) -> Any:
    call = next(call for call in reversed(mocked.calls) if call.request.method == method)
    body = call.request.body
    assert isinstance(body, (str, bytes))
    return json.loads(body)


def settings_of(mocked: responses.RequestsMock, method: str) -> dict[str, Any]:
    return {item["name"]: item["value"] for item in body_of(mocked, method)["option_connections"]}


@pytest.fixture(autouse=True)
def no_sleep() -> Any:
    with mock.patch("octoxlabs._waiting.time.sleep") as sleep:
        yield sleep


# -- Adapters -----------------------------------------------------------------------------------------------------


def test_list_adapters(mocked: responses.RequestsMock) -> None:
    mocked.get(
        ADAPTERS_URL,
        json={"count": 1, "results": [ADAPTER]},
        match=[matchers.query_string_matcher("search=ad&groups=iam&categories=device&status_lt=4&page=1&size=20")],
    )

    result = run("adapters", "list", "-s", "ad", "--group", "iam", "--category", "device", "--configured")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)[0] | {"description": ""} == {
        "id": 16,
        "slug": "active-directory",
        "name": "Active Directory",
        "status": "ok",
        "connections": 2,
        "categories": ["device", "user"],
        "groups": ["iam"],
        "beta": False,
        "description": "",
        "mappings": {},
    }


def mapped(adapter_id: int, slug: str, status: int = 1, **mappings: list[str]) -> dict[str, Any]:
    return {"id": adapter_id, "name": slug, "slug": slug, "status": status, "mappings": mappings}


EC2 = mapped(1, "aws-ec2", device=["IpAddresses", "OS.Type", "OS.IsWindowsServer"], policy=["PolicyId"])
AZURE = mapped(2, "azure", device=["IpAddresses", "OS.Type"])
ENTRA = mapped(3, "azure-entra", status=4, device=["OS.Type"], user=["Email"])


def test_list_adapters_that_fill_every_mapping(mocked: responses.RequestsMock) -> None:
    mocked.get(
        ADAPTERS_URL,
        json={"count": 3, "results": [EC2, AZURE, ENTRA]},
        match=[matchers.query_string_matcher("categories=device&page=1&size=500")],
    )

    result = run("adapters", "list", "--category", "device", "--mapping", "os.type", "--mapping", "device:IpAddresses")

    assert result.exit_code == 0, result.stderr
    assert [adapter["slug"] for adapter in json.loads(result.stdout)] == ["aws-ec2", "azure"]
    assert json.loads(result.stdout)[0]["mappings"]["policy"] == ["PolicyId"]
    assert result.stderr == ""


def test_a_mapping_of_another_inventory_does_not_count(mocked: responses.RequestsMock) -> None:
    mocked.get(ADAPTERS_URL, json={"count": 3, "results": [EC2, AZURE, ENTRA]})

    result = run("adapters", "list", "--mapping", "user:OS.Type")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == []
    assert "No adapter fills every field given" in result.stderr
    assert "octoxlabs devices fields" in result.stderr


def test_adapters_filtered_by_mapping_are_paged_by_the_cli(mocked: responses.RequestsMock) -> None:
    adapters = [mapped(i, f"adapter-{i}", device=["Hostname"]) for i in range(1, 6)] + [AZURE]
    mocked.get(ADAPTERS_URL, json={"count": len(adapters), "results": adapters})

    result = run("adapters", "list", "--mapping", "Hostname", "--limit", "2", "--page", "2")

    assert result.exit_code == 0, result.stderr
    assert [adapter["slug"] for adapter in json.loads(result.stdout)] == ["adapter-3", "adapter-4"]
    assert result.stderr == "Showing 3-4 of 5 adapters. Use --page 3 to see more.\n"


@pytest.mark.parametrize(("state", "status"), [("ok", 1), ("warning", 2), ("error", 3), ("not-configured", 4)])
def test_list_adapters_in_a_state(mocked: responses.RequestsMock, state: str, status: int) -> None:
    mocked.get(
        ADAPTERS_URL,
        json={"count": 1, "results": [ADAPTER]},
        match=[matchers.query_string_matcher(f"status={status}&page=1&size=20")],
    )

    result = run("adapters", "list", "--status", state)

    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--status", "error", "--configured"], "use either --status or --configured/--not-configured"),
        (["--mapping", "device:"], "names no field"),
        (["--mapping", ":OS.Type"], "names no field"),
        (["--status", "broken"], "'broken' is not one of"),
    ],
)
def test_list_adapters_usage_errors(args: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("adapters", "list", *args)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_get_adapter_and_its_options(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{ADAPTERS_URL}/16", json=ADAPTER)
    mocked.get(f"{ADAPTERS_URL}/16", json=ADAPTER)
    mocked.get(OPTIONS_URL, json=SCHEMA)

    assert json.loads(run("adapters", "get", "16").stdout)["slug"] == "active-directory"
    options = json.loads(run("adapters", "options", "16").stdout)

    assert options[0] == {
        "name": "host",
        "label": "Host",
        "type": "char",
        "required": True,
        "secret": False,
        "default": None,
        "choices": None,
        "advanced": False,
    }
    assert [option["name"] for option in options if option["secret"]] == ["password", "token"]


# -- Connections --------------------------------------------------------------------------------------------------


def test_list_connections(mocked: responses.RequestsMock) -> None:
    mocked.get(
        ADAPTERS_URL, json={"count": 1, "results": [ADAPTER]}, match=[matchers.query_param_matcher(
            {"search": "active-directory", "page": "1", "size": "500"})]
    )  # fmt: skip
    listed = {key: value for key, value in connection().items() if key != "option_connections"}
    mocked.get(
        CONNECTIONS_URL,
        json={"count": 1, "results": [listed]},
        match=[matchers.query_string_matcher("adapter=16&connector=1&enabled=true&status=false&page=1&size=20")],
    )

    result = run("connections", "list", "-a", "active-directory", "--connector", "1", "--enabled", "--failing")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {
            "id": 5,
            "name": "dc01",
            "description": "",
            "adapter": "active-directory",
            "adapter_id": 16,
            "connector": "Default",
            "connector_id": 1,
            "enabled": True,
            "last_test": "passed",
            "created_at": "2026-12-01T10:00:00+03:00",
        }
    ]


def test_get_connection_shows_its_settings(mocked: responses.RequestsMock) -> None:
    mocked.get(CONNECTION_URL, json=connection(status=None))

    data = json.loads(run("connections", "get", "5").stdout)

    assert data["last_test"] is None
    assert data["settings"] == {
        "host": "dc01",
        "port": 636,
        "keytab": None,
        "notes": None,
        "password": "**********",
        "token": None,
    }


def test_get_connection_as_a_table_has_a_row_a_setting(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    mocked.get(CONNECTION_URL, json=connection(status=False))

    result = run("connections", "get", "5", "-o", "table")

    assert "setting host" in result.stdout
    assert "**********" in result.stdout
    assert "failed" in result.stdout


def test_create_connection(mocked: responses.RequestsMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    keytab = tmp_path / "svc.keytab"
    keytab.write_bytes(KEYTAB)
    notes = tmp_path / "notes.txt"
    notes.write_text("long text")
    mocked.get(f"{ADAPTERS_URL}/16", json=ADAPTER)
    mocked.get(OPTIONS_URL, json=SCHEMA)  # for the files
    mocked.get(OPTIONS_URL, json=SCHEMA)  # the SDK's check
    mocked.post(CONNECTIONS_URL, status=201, json=connection(id=31))

    result = run(
        "connections", "create", "-a", "16", "--name", "dc01", "--description", "main", "--option", "host=dc01",
        "--option", "port=389", "--option-file", f"keytab={keytab}", "--option-file", f"notes={notes}",
        "--secret", "password", "--connector", "1", "--disabled",
        stdin="s3cret\n",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    body = body_of(mocked, "POST")
    assert (body["adapter"], body["name"], body["description"], body["enabled"], body["connector"]) == (
        16, "dc01", "main", False, 1,
    )  # fmt: skip
    assert settings_of(mocked, "POST") == {
        "host": "dc01",
        "port": 389,
        "keytab": "data:application/octet-stream;base64," + base64.b64encode(KEYTAB).decode(),
        "notes": "long text",
        "password": "s3cret",
    }
    assert "Created connection 31. Test it with: octoxlabs connections test 31" in result.stderr
    assert "s3cret" not in result.stdout


def test_create_reports_a_wrong_setting_before_sending(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{ADAPTERS_URL}/16", json=ADAPTER)
    mocked.get(OPTIONS_URL, json=SCHEMA)

    result = run("connections", "create", "-a", "16", "--name", "x", "--option", "host=a", "--option", "port=abc")

    assert result.exit_code == ExitCode.USAGE
    assert "port takes an integer, not 'abc'" in result.stderr
    assert "octoxlabs adapters options active-directory" in result.stderr


def test_create_from_an_options_file(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{ADAPTERS_URL}/16", json=ADAPTER)
    mocked.get(OPTIONS_URL, json=SCHEMA)
    mocked.post(CONNECTIONS_URL, status=201, json=connection())

    result = run(
        "connections", "create", "-a", "16", "-n", "x", "--options-file", "-", "--option", "port=1",
        stdin='{"host": "dc01", "password": "p", "port": 2}',
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert settings_of(mocked, "POST") == {"host": "dc01", "password": "p", "port": 1}


@pytest.mark.parametrize(
    ("args", "stdin", "message"),
    [
        (["--option", "nameonly"], None, "'nameonly' is not NAME=VALUE"),
        (["--options-file", "-"], "[1]", "holds a JSON object"),
        (["--options-file", "-"], "{", "the file is not JSON"),
        (["--secret", "a", "--secret", "b"], "x", "standard input holds one secret"),
        (["--options-file", "-", "--secret", "a"], "{}", "standard input holds one secret"),
        (["--secret", "password"], "", "the value of password is empty"),
    ],
)
def test_create_refuses_bad_input(
    mocked: responses.RequestsMock, args: list[str], stdin: str | None, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    mocked.get(f"{ADAPTERS_URL}/16", json=ADAPTER)

    result = run("connections", "create", "-a", "16", "-n", "x", *args, stdin=stdin)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_secrets_are_asked_for_at_a_terminal(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(CONNECTION_URL, json=connection())
    mocked.get(OPTIONS_URL, json=SCHEMA)
    mocked.put(CONNECTION_URL, json=connection())

    result = run(
        "connections", "update", "5", "--option", "host=dc02", "--secret", "password", "--secret", "token",
        stdin="p1\np1\nt1\nt1\n",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    settings = settings_of(mocked, "PUT")
    assert (settings["host"], settings["password"], settings["token"]) == ("dc02", "p1", "t1")


def test_update_plain_fields(mocked: responses.RequestsMock) -> None:
    mocked.patch(
        CONNECTION_URL,
        json=connection(name="dc02"),
        match=[matchers.json_params_matcher({"name": "dc02", "description": "d", "enabled": False, "connector": 2})],
    )

    result = run("connections", "update", "5", "-n", "dc02", "--description", "d", "--disabled", "--connector", "2")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["name"] == "dc02"


def test_update_settings_keeps_the_others(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    keytab = tmp_path / "k"
    keytab.write_bytes(b"k")
    mocked.get(CONNECTION_URL, json=connection())  # the adapter, for the file
    mocked.get(OPTIONS_URL, json=SCHEMA)  # the file's type
    mocked.get(CONNECTION_URL, json=connection())  # the SDK's merge
    mocked.get(OPTIONS_URL, json=SCHEMA)  # the SDK's check
    mocked.put(CONNECTION_URL, json=connection())

    result = run(
        "connections", "update", "5", "--option", "port=1", "--clear-option", "notes",
        "--option-file", f"keytab={keytab}",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert settings_of(mocked, "PUT") == {
        "host": "dc01",
        "port": 1,
        "keytab": "data:application/octet-stream;base64,aw==",
        "notes": None,
        "password": "**********",
        "token": None,
    }


def test_update_needs_the_secrets_when_the_host_moves(mocked: responses.RequestsMock) -> None:
    mocked.get(CONNECTION_URL, json=connection())
    mocked.get(OPTIONS_URL, json=SCHEMA)

    result = run("connections", "update", "5", "--option", "host=dc02")

    assert result.exit_code == ExitCode.USAGE
    assert "give password again" in result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "give at least one thing to change"),
        (["--option", "port=1", "--clear-option", "port"], "port is both set and cleared"),
    ],
)
def test_update_usage_errors(args: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("connections", "update", "5", *args)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


# -- Testing ------------------------------------------------------------------------------------------------------


def test_one_connection_is_tested_at_once(mocked: responses.RequestsMock) -> None:
    mocked.get(CONNECTION_URL, json=connection())
    mocked.post(f"{BASE_URL}/adapters/test/5", json={"data": {"Account": "1"}, "status": 200})

    result = run("connections", "test", "5")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) | {"data": None} == {
        "connection_id": 5,
        "connection": None,
        "adapter": None,
        "ok": True,
        "status_code": 200,
        "error": None,
        "message": None,
        "data": None,
    }


def test_a_failed_test_ends_with_exit_code_11(mocked: responses.RequestsMock) -> None:
    mocked.get(CONNECTION_URL, json=connection())
    mocked.post(f"{BASE_URL}/adapters/test/5", status=400, json={"data": {"detail": "Bad password"}, "status": 401})

    result = run("connections", "test", "5", "-o", "table")

    assert result.exit_code == ExitCode.JOB_FAILED
    assert result.stdout == "Connection 5: failed (status 401): Bad password\n"
    assert "connections get 5" in result.stderr


def test_a_passed_test_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(CONNECTION_URL, json=connection())
    mocked.post(f"{BASE_URL}/adapters/test/5", json={"data": True})

    assert run("connections", "test", "5", "-o", "table").stdout == "Connection 5: passed\n"


def test_many_connections_start_a_job(mocked: responses.RequestsMock) -> None:
    mocked.post(TEST_URL, status=202, json={"job_id": "j1"}, match=[matchers.json_params_matcher(
        {"connection_ids": [5, 6]})])  # fmt: skip

    result = run("connections", "test", "5", "6")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"job_id": "j1", "status": "processing"}
    assert "connections test-job j1 --wait" in result.stderr


DONE = {
    "status": "completed",
    "total": 2,
    "processed": 2,
    "successful": 1,
    "failed": 1,
    "results": [
        {"connection_id": 5, "connection_name": "dc01", "adapter_name": "AD", "ok": True, "status_code": 200,
         "detail": True},
        {"connection_id": 6, "connection_name": "dc02", "adapter_name": "AD", "ok": False, "error": "timeout",
         "detail": "Connection test timed out."},
    ],
}  # fmt: skip


def test_waiting_for_an_adapters_connections(mocked: responses.RequestsMock) -> None:
    mocked.get(ADAPTERS_URL, json={"count": 1, "results": [ADAPTER]})
    mocked.post(
        TEST_URL,
        status=202,
        json={"job_id": "j1"},
        match=[matchers.json_params_matcher({"adapter_slugs": ["active-directory"], "all_enabled": True})],
    )
    mocked.get(f"{TEST_URL}/status/j1", json={"status": "processing", "total": 2, "processed": 1})
    mocked.get(f"{TEST_URL}/status/j1", json=DONE)

    result = run("connections", "test", "-a", "active-directory", "--enabled", "--wait")

    assert result.exit_code == ExitCode.JOB_FAILED
    rows = json.loads(result.stdout)
    assert [(row["connection_id"], row["ok"], row["error"]) for row in rows] == [
        (5, True, None),
        (6, False, "timeout"),
    ]
    assert "1 passed, 1 failed, of 2 connections" in result.stderr
    assert "1 of 2 connections failed their test" in result.stderr


def test_all_enabled_connections(mocked: responses.RequestsMock) -> None:
    mocked.post(TEST_URL, status=202, json={"job_id": "j1"}, match=[matchers.json_params_matcher(
        {"all_enabled": True})])  # fmt: skip
    mocked.get(f"{TEST_URL}/status/j1", json=DONE | {"failed": 0, "successful": 2, "results": []})

    result = run("connections", "test", "--all", "--wait")

    assert result.exit_code == 0, result.stderr


def test_test_job_shows_progress_or_results(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{TEST_URL}/status/j1", json={"status": "processing", "total": 4, "processed": 1})
    mocked.get(f"{TEST_URL}/status/j1", json={"status": "failed", "error": "broker down"})

    first = run("connections", "test-job", "j1", "-o", "table")
    second = run("connections", "test-job", "j1", "--wait")

    assert first.stdout == "Connection test j1: 1 of 4 tested\n"
    assert second.exit_code == ExitCode.JOB_FAILED
    assert "Connection test j1 failed: broker down" in second.stderr


def test_waiting_times_out(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = iter(range(100))
    monkeypatch.setattr("octoxlabs._waiting.time.monotonic", lambda: 0.0 if next(calls) == 0 else 100.0)
    mocked.get(f"{TEST_URL}/status/j1", json={"status": "processing"})

    result = run("connections", "test-job", "j1", "--wait", "--wait-timeout", "5")

    assert result.exit_code == ExitCode.WAIT_TIMEOUT
    assert "connections test-job j1 --wait" in result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "give connection ids, --adapter or --all"),
        (["5", "--all"], "not both"),
    ],
)
def test_test_usage_errors(args: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("connections", "test", *args)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


# -- Enabling and deleting ----------------------------------------------------------------------------------------


def test_enable_and_disable_connections(mocked: responses.RequestsMock) -> None:
    mocked.patch(f"{CONNECTIONS_URL}/5", json=connection(), match=[matchers.json_params_matcher({"enabled": True})])
    mocked.patch(f"{CONNECTIONS_URL}/6", json=connection(), match=[matchers.json_params_matcher({"enabled": True})])
    mocked.get(ADAPTERS_URL, json={"count": 1, "results": [ADAPTER]})
    mocked.post(
        f"{BASE_URL}/adapters/connections-enabled",
        json={},
        match=[matchers.json_params_matcher({"adapter_id": 16, "enabled": False})],
    )

    enabled = run("connections", "enable", "5", "6", "5", "-o", "table")
    disabled = run("connections", "disable", "-a", "active-directory")

    assert enabled.stdout == "Enabled 5, 6\n"
    assert json.loads(disabled.stdout) == {"enabled": False, "adapter": "active-directory"}


def test_every_connection_needs_a_confirmation(mocked: responses.RequestsMock) -> None:
    refused = run("connections", "disable", "--all")
    mocked.post(
        f"{BASE_URL}/adapters/connections-enabled", json={}, match=[matchers.json_params_matcher({"enabled": False})]
    )
    done = run("connections", "disable", "--all", "--yes", "-o", "table")

    assert refused.exit_code == ExitCode.USAGE
    assert "Disabling every connection needs a confirmation" in refused.stderr
    assert done.stdout == "Disabled every connection\n"


def test_enable_needs_one_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("connections", "enable", "5", "--all")

    assert result.exit_code == ExitCode.USAGE
    assert "give connection ids, --adapter or --all" in result.stderr


def test_delete_connections(mocked: responses.RequestsMock) -> None:
    mocked.get(CONNECTION_URL, json=connection())
    mocked.delete(CONNECTION_URL, status=204)

    result = run("connections", "delete", "5", "--yes")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"deleted": [5]}


def test_delete_asks_first(mocked: responses.RequestsMock) -> None:
    mocked.get(CONNECTION_URL, json=connection())

    result = run("connections", "delete", "5")

    assert result.exit_code == ExitCode.USAGE
    assert "Deleting connections needs a confirmation" in result.stderr


def test_test_job_waits_for_the_results(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{TEST_URL}/status/j1", json=DONE | {"failed": 0, "successful": 2})

    result = run("connections", "test-job", "j1", "--wait", "-o", "jsonl")

    assert result.exit_code == 0, result.stderr
    assert len(result.stdout.splitlines()) == 2
    assert "2 passed, 0 failed, of 2 connections" in result.stderr
