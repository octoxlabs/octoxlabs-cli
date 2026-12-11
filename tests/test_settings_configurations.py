from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import responses

from octoxlabs_cli import prompts
from octoxlabs_cli.commands.settings import schedules
from octoxlabs_cli.errors import ExitCode
from octoxlabs_cli.output import format_duration
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

URL = f"{BASE_URL}/configurations"
SCHEDULES_URL = f"{URL}/schedule"


def sent(call: Any) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(call.request.body)
    return body


# -- System and license ---------------------------------------------------------------------------------------------


SYSTEM = {
    "system": {"name": "octo-1", "processor": "Xeon", "version": "6.10.11"},
    "boot": {"uptime": {"days": 3, "hours": 4, "minutes": 5, "seconds": 6}},
    "cpu": {"virtual_count": 8, "total_usage": 12.5},
    "memory": {"total": "15.43 GB", "percentage": 61.2},
    "disk": {"total": "95.82 GB", "used_percentage": 35.5, "limit_percentage": 80},
    "elasticsearch": {"cluster_health": {"status": "green"}},
}


@pytest.mark.usefixtures("token_exchange")
def test_system_as_json_has_the_details(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/system", json=SYSTEM)

    data = json.loads(run("settings", "system", "get").stdout)

    assert data["uptime"] == "3d 4h 5m"
    assert (data["version"], data["disk_usage"], data["disk_limit"], data["elasticsearch_status"]) == (
        "6.10.11",
        35.5,
        80.0,
        "green",
    )
    assert data["details"] == SYSTEM


@pytest.mark.usefixtures("token_exchange")
def test_system_as_a_table_leaves_the_details_out(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/system", json={})

    result = run("settings", "system", "get", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "details" not in result.stdout


@pytest.mark.parametrize(
    ("minutes", "text"), [(0, "0m"), (59, "59m"), (61, "1h 1m"), (24 * 60, "1d"), (24 * 60 + 5, "1d 5m")]
)
def test_format_duration(minutes: int, text: str) -> None:
    assert format_duration(timedelta(minutes=minutes, seconds=30)) == text


@pytest.mark.parametrize(
    ("duration", "text"),
    [
        (timedelta(0), "0s"),
        (timedelta(seconds=-5), "0s"),
        (timedelta(seconds=42), "42s"),
        (timedelta(minutes=9, seconds=28), "9m 28s"),
        (timedelta(hours=1, seconds=5), "1h 5s"),
        (timedelta(days=1, hours=2, minutes=3, seconds=4), "1d 2h 3m 4s"),
    ],
)
def test_format_duration_with_seconds(duration: timedelta, text: str) -> None:
    assert format_duration(duration, seconds=True) == text


LICENSE = {
    "key": "secret-key",
    "license": "gAAAAA**********==",
    "start_time": "2026-12-02T17:08:31+03:00",
    "end_time": "2036-10-10T17:08:31+03:00",
    "modules": ["devices"],
    "license_type": "custom",
    "is_active": True,
    "remaining_days": 3593,
    "company_count": 10,
}


@pytest.mark.usefixtures("token_exchange")
def test_license_never_shows_the_key(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/license", json=LICENSE)

    result = run("settings", "license", "get")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["remaining_days"] == 3593
    assert "secret-key" not in result.stdout
    assert "gAAAAA" not in result.stdout


@pytest.mark.usefixtures("token_exchange")
def test_apply_a_license_from_a_file(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    applied = mocked.patch(f"{URL}/license", json=LICENSE)
    path = tmp_path / "octox.license"
    path.write_text("gAAAA-new\n", encoding="utf-8")

    result = run("settings", "license", "apply", "--file", str(path), "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(applied.calls[0]) == {"new_license": "gAAAA-new"}
    assert result.stdout.startswith("Installed the license, until 2036-10-1")


@pytest.mark.usefixtures("token_exchange")
def test_apply_a_license_from_stdin(mocked: responses.RequestsMock) -> None:
    applied = mocked.patch(f"{URL}/license", json=LICENSE | {"end_time": None})

    result = run("settings", "license", "apply", "-o", "table", stdin="gAAAA-piped\n")

    assert result.exit_code == 0, result.stderr
    assert sent(applied.calls[0]) == {"new_license": "gAAAA-piped"}
    assert result.stdout == "Installed the license\n"


def test_apply_needs_a_license() -> None:
    result = run("settings", "license", "apply", stdin="  \n")

    assert result.exit_code == ExitCode.USAGE
    assert "the license is empty" in result.stderr


def test_apply_at_a_terminal_needs_a_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)

    result = run("settings", "license", "apply")

    assert result.exit_code == ExitCode.USAGE
    assert "give the license with --file" in result.stderr


# -- Schedules ------------------------------------------------------------------------------------------------------


AT_FOUR = {"id": 1, "days": "0,1,2,3,4,5,6", "start_time": "04:00:00", "enabled": True, "interval_type": None}
EVERY_TWO_HOURS = {
    "id": 2,
    "days": "1,2,3,4,5",
    "start_time": None,
    "enabled": False,
    "interval_type": "hour",
    "interval": 2,
}


@pytest.mark.usefixtures("token_exchange")
def test_list_schedules(mocked: responses.RequestsMock) -> None:
    mocked.get(SCHEDULES_URL, json={"count": 3, "results": [AT_FOUR, EVERY_TWO_HOURS, {"id": 3, "days": "0,6"}]})

    result = run("settings", "schedules", "list")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {"id": 1, "runs": "at 04:00", "at": "04:00", "every": None, "days": "daily", "enabled": True},
        {"id": 2, "runs": "every 2h", "at": None, "every": "2h", "days": "weekdays", "enabled": False},
        {"id": 3, "runs": None, "at": None, "every": None, "days": "weekends", "enabled": False},
    ]


@pytest.mark.parametrize(
    ("days", "text"), [([1, 3, 5], "mon,wed,fri"), ([0, 1, 2, 3, 4, 5, 6], "daily"), ([6, 0], "weekends")]
)
def test_format_days(days: list[int], text: str) -> None:
    assert schedules.format_days(days) == text


@pytest.mark.parametrize(
    ("value", "days"),
    [
        ("mon,wed", [1, 3]),
        ("Friday, sun", [0, 5]),
        ("weekdays,sat", [1, 2, 3, 4, 5, 6]),
        ("daily", [0, 1, 2, 3, 4, 5, 6]),
    ],
)
def test_parse_days(value: str, days: list[int]) -> None:
    assert schedules.parse_days(value) == days


@pytest.mark.usefixtures("token_exchange")
def test_create_a_schedule_at_a_time_of_day(mocked: responses.RequestsMock) -> None:
    created = mocked.post(SCHEDULES_URL, status=201, json=AT_FOUR | {"days": "1,3"})

    result = run("settings", "schedules", "create", "--at", "04:00", "--days", "mon,wed", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(created.calls[0]) == {
        "days": "1,3",
        "enabled": True,
        "start_time": "04:00:00",
        "interval_type": None,
        "interval": None,
    }
    assert result.stdout == "Created the schedule 1: at 04:00, mon,wed\n"


@pytest.mark.usefixtures("token_exchange")
def test_create_a_disabled_schedule_every_so_often(mocked: responses.RequestsMock) -> None:
    created = mocked.post(SCHEDULES_URL, status=201, json=EVERY_TWO_HOURS)

    result = run("settings", "schedules", "create", "--every", "2 hours", "--disabled")

    assert result.exit_code == 0, result.stderr
    assert sent(created.calls[0]) == {
        "days": "0,1,2,3,4,5,6",
        "enabled": False,
        "interval_type": "hour",
        "interval": 2,
    }


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ([], "give one of --at and --every"),
        (["--at", "04:00", "--every", "1h"], "give one of --at and --every"),
        (["--at", "25:00"], "25:00 is not a time of day"),
        (["--every", "soon"], "soon is not an interval"),
        (["--every", "45m"], "a discovery runs every 15m or 30m, or every 1h to 11h"),
        (["--every", "12h"], "a discovery runs every 15m or 30m"),
        (["--at", "04:00", "--days", "someday"], "someday is not a day"),
        (["--at", "04:00", "--days", ","], "give one or more days"),
    ],
)
def test_create_refuses(options: list[str], message: str) -> None:
    result = run("settings", "schedules", "create", *options)

    assert result.exit_code == ExitCode.USAGE
    assert message in " ".join(result.stderr.replace("│", " ").split())


@pytest.mark.usefixtures("token_exchange")
def test_update_a_schedule(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{SCHEDULES_URL}/2", json=EVERY_TWO_HOURS)
    updated = mocked.put(f"{SCHEDULES_URL}/2", json=EVERY_TWO_HOURS | {"interval_type": "minute", "interval": 30})

    result = run("settings", "schedules", "update", "2", "--every", "30m", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0])["interval"] == 30
    assert result.stdout == "Updated the schedule 2: every 30m, weekdays, disabled\n"


@pytest.mark.usefixtures("token_exchange")
def test_enable_a_schedule(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{SCHEDULES_URL}/1", json=AT_FOUR | {"enabled": False})
    updated = mocked.put(f"{SCHEDULES_URL}/1", json=AT_FOUR)

    result = run("settings", "schedules", "update", "1", "--enable", "--days", "daily", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0])["enabled"] is True
    assert result.stdout == "Updated the schedule 1: at 04:00, daily\n"


def test_update_needs_a_change() -> None:
    result = run("settings", "schedules", "update", "1")

    assert result.exit_code == ExitCode.USAGE
    assert "give at least one of --at" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_get_and_delete_schedules(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{SCHEDULES_URL}/1", json=AT_FOUR)
    mocked.get(f"{SCHEDULES_URL}/2", json=EVERY_TWO_HOURS)
    mocked.delete(f"{SCHEDULES_URL}/1", status=204)
    mocked.delete(f"{SCHEDULES_URL}/2", status=204)

    shown = run("settings", "schedules", "get", "1")
    deleted = run("settings", "schedules", "delete", "1", "2", "1", "--yes", "-o", "table")

    assert json.loads(shown.stdout)["runs"] == "at 04:00"
    assert deleted.exit_code == 0, deleted.stderr
    assert deleted.stdout == "Deleted the schedules 1, 2\n"


@pytest.mark.usefixtures("token_exchange")
def test_delete_asks_first(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{SCHEDULES_URL}/1", json=AT_FOUR)

    result = run("settings", "schedules", "delete", "1")

    assert result.exit_code == ExitCode.USAGE
    assert "Deleting schedules needs a confirmation" in result.stderr


# -- Advanced -------------------------------------------------------------------------------------------------------


ADVANCED = {"log_keep_days": 30, "mandatory_otp": False, "remember_me_lifetime": 43200, "log_level": 10, "note": None}


@pytest.mark.usefixtures("token_exchange")
def test_get_advanced(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/advanced", json=ADVANCED)

    assert json.loads(run("settings", "advanced", "get").stdout) == ADVANCED


@pytest.mark.usefixtures("token_exchange")
def test_update_advanced_reads_values_as_the_fields_types(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/advanced", json=ADVANCED)
    updated = mocked.patch(f"{URL}/advanced", json=ADVANCED | {"log_keep_days": 7, "mandatory_otp": True})

    result = run("settings", "advanced", "update", "log_keep_days=7", "mandatory_otp=yes", "note=null", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0]) == {"log_keep_days": 7, "mandatory_otp": True, "note": None}
    assert result.stdout == "Updated log_keep_days=7, mandatory_otp=true, note=null\n"


@pytest.mark.usefixtures("token_exchange")
def test_update_advanced_keeps_text_for_text_fields(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/advanced", json=ADVANCED | {"label": "a"})
    updated = mocked.patch(f"{URL}/advanced", json=ADVANCED)

    run("settings", "advanced", "update", "label=b c", "note=text", "mandatory_otp=off")

    assert sent(updated.calls[0]) == {"label": "b c", "note": "text", "mandatory_otp": False}


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ("log_keep_days", "log_keep_days is not FIELD=VALUE"),
        ("=3", "=3 is not FIELD=VALUE"),
        ("nope=1", "nope is not a field of the advanced configuration; the fields are log_keep_days, log_level"),
        ("mandatory_otp=maybe", "mandatory_otp is true or false, not maybe"),
        ("log_keep_days=week", "log_keep_days is a whole number, not week"),
    ],
)
def test_update_advanced_refuses(mocked: responses.RequestsMock, setting: str, message: str) -> None:
    mocked.get(f"{URL}/advanced", json=ADVANCED)

    result = run("settings", "advanced", "update", setting)

    assert result.exit_code == ExitCode.USAGE
    assert message in " ".join(result.stderr.replace("│", " ").split())


# -- LDAP -----------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_ldap(mocked: responses.RequestsMock) -> None:
    ldap = {"id": 1, "ip": "10.0.0.5", "port": 636, "domain": "corp.example", "authentication_type": "ntlm"}
    mocked.get(f"{URL}/ldap", json={"count": 1, "results": [ldap]})

    result = run("settings", "ldap", "get")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["host"] == "10.0.0.5"
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize("results", [[], [{"id": 1, "ip": "", "domain": ""}]])
def test_ldap_not_configured(mocked: responses.RequestsMock, results: list[dict[str, Any]]) -> None:
    mocked.get(f"{URL}/ldap", json={"count": len(results), "results": results})

    result = run("settings", "ldap", "get")

    assert result.exit_code == 0, result.stderr
    assert "LDAP sign-in is not configured." in result.stderr


# -- SMTP -----------------------------------------------------------------------------------------------------------


SMTP = {
    "smtp_host": "mail.example.com",
    "smtp_port": 587,
    "smtp_sender": "octox@example.com",
    "smtp_username": "octox",
    "smtp_password": "**********",
    "smtp_use_tls": True,
    "last_check": True,
}


@pytest.mark.usefixtures("token_exchange")
def test_smtp_never_shows_the_password(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/smtp", json=SMTP)

    data = json.loads(run("settings", "smtp", "get").stdout)

    assert data == {
        "host": "mail.example.com",
        "port": 587,
        "sender": "octox@example.com",
        "username": "octox",
        "has_password": True,
        "use_tls": True,
        "last_check_ok": True,
    }


@pytest.mark.usefixtures("token_exchange")
def test_update_smtp_with_a_password(mocked: responses.RequestsMock) -> None:
    updated = mocked.patch(f"{URL}/smtp", json=SMTP)

    result = run(
        "settings", "smtp", "update", "--host", "relay.example.com", "--no-tls", "--password-stdin", "-o", "table",
        stdin="s3cret\n",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0]) == {
        "smtp_host": "relay.example.com",
        "smtp_password": "s3cret",
        "smtp_use_tls": False,
    }
    assert "Warning" not in result.stderr
    assert result.stdout == "Updated the SMTP configuration\n"


@pytest.mark.usefixtures("token_exchange")
def test_moving_smtp_without_the_password_warns(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/smtp", json=SMTP)
    mocked.patch(f"{URL}/smtp", json=SMTP)

    result = run("settings", "smtp", "update", "--host", "relay.example.com")

    assert result.exit_code == 0, result.stderr
    assert "The stored password stays, and the platform signs in to relay.example.com with it" in " ".join(
        result.stderr.split()
    )


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("options", "stored"),
    [
        (["--host", "mail.example.com"], SMTP),
        (["--port", "2525"], SMTP | {"smtp_password": None}),
    ],
)
def test_smtp_update_does_not_warn_without_a_move_or_a_password(
    mocked: responses.RequestsMock, options: list[str], stored: dict[str, Any]
) -> None:
    mocked.get(f"{URL}/smtp", json=stored)
    mocked.patch(f"{URL}/smtp", json=SMTP)

    result = run("settings", "smtp", "update", *options)

    assert result.exit_code == 0, result.stderr
    assert "Warning" not in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_update_smtp_without_moving_it(mocked: responses.RequestsMock) -> None:
    updated = mocked.patch(f"{URL}/smtp", json=SMTP)

    result = run("settings", "smtp", "update", "--sender", "noreply@example.com", "--username", "u")

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0]) == {"smtp_sender": "noreply@example.com", "smtp_username": "u"}


def test_update_smtp_needs_a_change() -> None:
    result = run("settings", "smtp", "update")

    assert result.exit_code == ExitCode.USAGE
    assert "give at least one of --host" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_send_a_test_mail(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/smtp", json=SMTP)
    mocked.get(f"{URL}/smtp", json=SMTP)
    tested = mocked.post(f"{URL}/smtp", json={"detail": "successfully"})

    result = run("settings", "smtp", "test", "--to", "a@example.com", "--to", "b@example.com", "--to", "a@example.com")

    assert result.exit_code == 0, result.stderr
    assert sent(tested.calls[0])["mail_recipient"] == "a@example.com;b@example.com"
    assert json.loads(result.stdout) == {"sent": True, "to": ["a@example.com", "b@example.com"]}


@pytest.mark.usefixtures("token_exchange")
def test_a_test_mail_needs_a_mail_server(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/smtp", json=SMTP | {"smtp_host": ""})

    result = run("settings", "smtp", "test", "--to", "a@example.com")

    assert result.exit_code == ExitCode.ERROR
    assert "No mail server is set" in result.stderr
    assert "settings smtp update --host" in result.stderr


# -- Syslog ---------------------------------------------------------------------------------------------------------


SYSLOG = {
    "host": "logs.example.com",
    "port": 514,
    "protocol": "udp",
    "send_user_activities": True,
    "send_discovery_logs": True,
}


@pytest.mark.usefixtures("token_exchange")
def test_syslog(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/syslog", json=SYSLOG)

    assert json.loads(run("settings", "syslog", "get").stdout) == {
        "host": "logs.example.com",
        "port": 514,
        "protocol": "udp",
        "send_user_activities": True,
        "send_discovery_logs": True,
    }


@pytest.mark.usefixtures("token_exchange")
def test_update_syslog(mocked: responses.RequestsMock) -> None:
    updated = mocked.patch(f"{URL}/syslog", json=SYSLOG | {"protocol": "tcp"})

    result = run(
        "settings", "syslog", "update", "--protocol", "TCP", "--port", "6514", "--no-user-activities",
        "--discovery-logs", "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0]) == {
        "port": 6514,
        "protocol": "tcp",
        "send_user_activities": False,
        "send_discovery_logs": True,
    }
    assert result.stdout == "Updated the syslog configuration\n"


@pytest.mark.usefixtures("token_exchange")
def test_turn_syslog_off(mocked: responses.RequestsMock) -> None:
    updated = mocked.patch(f"{URL}/syslog", json=SYSLOG | {"host": None})

    result = run("settings", "syslog", "update", "--host", "")

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0]) == {"host": ""}


def test_update_syslog_needs_a_change() -> None:
    result = run("settings", "syslog", "update")

    assert result.exit_code == ExitCode.USAGE
    assert "give at least one of --host" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_send_a_test_syslog_message(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/syslog", json=SYSLOG)
    mocked.post(f"{URL}/syslog", json={"detail": "Sent it. Check your syslog messages."})

    result = run("settings", "syslog", "test", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Sent it. Check your syslog messages.\n"


@pytest.mark.usefixtures("token_exchange")
def test_a_test_syslog_message_needs_a_server(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/syslog", json=SYSLOG | {"host": None})

    result = run("settings", "syslog", "test")

    assert result.exit_code == ExitCode.ERROR
    assert "Syslog is off: no server is set" in result.stderr


# -- AVM ------------------------------------------------------------------------------------------------------------


AVM = {
    "http_proxy": "",
    "https_proxy": "http://proxy:3128",
    "proxy_username": "octox",
    "proxy_password": "**********",
    "last_check": True,
    "avm_token": "0123456789abcdef0123456789abcdef01234567",
    "enabled": True,
    "enrichment_filter": None,
}


@pytest.mark.usefixtures("token_exchange")
def test_avm_never_shows_the_token(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/avm", json=AVM)

    result = run("settings", "avm", "get")

    assert json.loads(result.stdout) == {
        "enabled": True,
        "has_token": True,
        "http_proxy": None,
        "https_proxy": "http://proxy:3128",
        "proxy_username": "octox",
        "has_proxy_password": True,
        "enrichment_query_id": None,
        "last_check_ok": True,
    }
    assert "0123456789abcdef" not in result.stdout


@pytest.mark.usefixtures("token_exchange")
def test_update_avm(mocked: responses.RequestsMock) -> None:
    updated = mocked.patch(f"{URL}/avm", json=AVM)

    result = run(
        "settings", "avm", "update", "--disable", "--token-stdin", "--enrichment-query", "q-1", "-o", "table",
        stdin="t0ken\n",
    )  # fmt: skip
    cleared = run("settings", "avm", "update", "--enrichment-query", "NONE", "--http-proxy", "")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Updated the AVM configuration\n"
    assert sent(updated.calls[0]) == {"enabled": False, "avm_token": "t0ken", "enrichment_filter": "q-1"}
    assert cleared.exit_code == 0, cleared.stderr
    assert sent(updated.calls[1]) == {"http_proxy": "", "enrichment_filter": None}


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("options", "stored", "warns"),
    [
        (["--https-proxy", "http://other:3128"], AVM, True),
        (["--https-proxy", "http://proxy:3128"], AVM, False),
        (["--http-proxy", "http://other:3128"], AVM | {"proxy_password": ""}, False),
    ],
)
def test_moving_the_avm_proxy_without_its_password_warns(
    mocked: responses.RequestsMock, options: list[str], stored: dict[str, Any], warns: bool
) -> None:
    mocked.get(f"{URL}/avm", json=stored)
    mocked.patch(f"{URL}/avm", json=AVM)

    result = run("settings", "avm", "update", *options)

    assert result.exit_code == 0, result.stderr
    assert ("The stored proxy password stays" in " ".join(result.stderr.split())) is warns


@pytest.mark.usefixtures("token_exchange")
def test_update_avm_with_the_proxy_password(mocked: responses.RequestsMock) -> None:
    updated = mocked.patch(f"{URL}/avm", json=AVM)

    result = run(
        "settings", "avm", "update", "--https-proxy", "http://other:3128", "--proxy-password-stdin", stdin="p\n"
    )

    assert result.exit_code == 0, result.stderr
    assert sent(updated.calls[0]) == {"https_proxy": "http://other:3128", "proxy_password": "p"}


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ([], "give at least one of --enable"),
        (["--token-stdin", "--proxy-password-stdin"], "standard input holds one secret"),
    ],
)
def test_avm_update_usage_errors(options: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("settings", "avm", "update", *options, stdin="x\n")

    assert result.exit_code == ExitCode.USAGE
    assert message in " ".join(result.stderr.split())


@pytest.mark.usefixtures("token_exchange")
def test_avm_test(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{URL}/avm", json=AVM)
    mocked.post(f"{URL}/avm", json={"detail": "Successfully connect to AVM Server"})
    mocked.get(f"{URL}/avm", json=AVM)
    mocked.post(f"{URL}/avm", status=400, json={"detail": "Failed to connect AVM Server"})
    mocked.get(f"{URL}/avm", json=AVM | {"avm_token": None})

    passed = run("settings", "avm", "test", "-o", "table")
    failed = run("settings", "avm", "test")
    unset = run("settings", "avm", "test")

    assert (passed.exit_code, passed.stdout) == (0, "Successfully connect to AVM Server\n")
    assert failed.exit_code == ExitCode.BAD_REQUEST
    assert "Failed to connect AVM Server" in failed.stderr
    assert unset.exit_code == ExitCode.ERROR
    assert "No AVM token is set" in unset.stderr
