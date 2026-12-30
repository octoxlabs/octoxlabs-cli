"""``octoxlabs reports``: making, waiting for, downloading and deleting reports, and their schedules."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.commands import reports
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

REPORTS_URL = f"{BASE_URL}/reports/reports"
DOWNLOAD_URL = f"{BASE_URL}/reports/download"
SCHEDULES_URL = f"{BASE_URL}/reports/schedules"
ZIP = b"PK\x03\x04zipped"


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter(range(1000))
    monkeypatch.setattr("octoxlabs._waiting.time.sleep", lambda seconds: None)
    monkeypatch.setattr("octoxlabs._waiting.time.monotonic", lambda: float(next(clock)))


def item(**fields: Any) -> dict[str, Any]:
    return {
        "id": 9,
        "title": "Linux",
        "template": "query_report",
        "report_format": "excel",
        "queries_names": ["Linux"],
        "inventory": "cryptographies",
        "report_fields": ["Hostname"],
        "file_name": "linux.xlsx",
        "status": 2,
        **fields,
    }


def report(report_id: int = 7, **fields: Any) -> dict[str, Any]:
    return {
        "id": report_id,
        "title": "Linux",
        "status": 2,
        "timestamp": "2026-12-09T10:00:00+03:00",
        "is_public": True,
        "user_full_name": "Ada Admin",
        "items": [item()],
        **fields,
    }


def page(*results: Any, count: int | None = None) -> dict[str, Any]:
    return {"count": len(results) if count is None else count, "results": list(results)}


def body(expected: dict[str, Any]) -> list[Any]:
    return [matchers.json_params_matcher(expected, strict_match=True)]


def output(result: Any) -> Any:
    assert result.exit_code == 0, result.output + result.stderr
    return json.loads(result.stdout)


def error_text(result: Any) -> str:
    return " ".join(re.sub(r"[│╭╮╰╯─]", " ", result.stderr).split())


def zip_answer(mocked: responses.RequestsMock, report_id: int = 7) -> None:
    mocked.get(
        f"{DOWNLOAD_URL}/{report_id}",
        body=ZIP,
        content_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename=linux_{report_id}.zip"},
    )


# -- Listing and reading --------------------------------------------------------------------------------------------


def test_list_with_filters(mocked: responses.RequestsMock) -> None:
    expected = {
        "status": "4",
        "template": "group_by",
        "report_format": "excel",
        "inventory": "cryptographies",
        "scheduled": "true",
        "search": "linux",
        "page": "1",
        "size": "20",
    }
    mocked.get(REPORTS_URL, match=[matchers.query_param_matcher(expected)], json=page(report(status=4)))

    [listed] = output(
        run(
            "reports", "list", "--status", "partial", "--template", "group_by", "--format", "xlsx", "-i", "pqc",
            "--scheduled", "-s", "linux",
        )
    )  # fmt: skip

    assert (listed["status"], listed["format"], listed["inventory"], listed["queries"]) == (
        "partial",
        "xlsx",
        "cryptographies",
        ["Linux"],
    )


def test_list_as_a_table(mocked: responses.RequestsMock) -> None:
    two_files = report(8, items=[item(), item(id=10, report_format="pdf")])
    mocked.get(REPORTS_URL, json=page(report(), two_files, count=2))

    result = run("reports", "list", "-o", "table")

    assert result.exit_code == 0
    assert "Ada Admin" in result.stdout


def test_get(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(items=[item(), item(id=10, report_format="pdf", status=3)]))

    got = output(run("reports", "get", "7"))

    assert got["format"] is None
    assert [(file["format"], file["status"]) for file in got["items"]] == [("xlsx", "done"), ("pdf", "failed")]


# -- Making ---------------------------------------------------------------------------------------------------------


def test_create(mocked: responses.RequestsMock) -> None:
    expected_item = {
        "title": "By OS",
        "description": "d",
        "discovery": 42,
        "template": "group_by",
        "report_format": "excel",
        "queries": ["q-1", "q-2"],
        "temporary_query": "",
        "dashboards": [3, 4],
        "inventory": "users",
        "report_fields": ["Name", "Email"],
        "options": {"group_by_field": "OS.Type"},
        "include_logo": True,
    }
    mocked.post(
        REPORTS_URL,
        match=body({"title": "By OS", "description": "d", "discovery": 42, "items": [expected_item]}),
        status=201,
        json=report(status=1),
    )

    result = run(
        "reports", "create", "-t", "By OS", "--format", "XLSX", "--template", "group_by", "--group-by", "OS.Type",
        "-q", "q-1,q-2", "--query", "", "--dashboard", "3,4", "-i", "users", "-f", "Name, Email", "--discovery", "42",
        "--description", "d", "--logo",
    )  # fmt: skip

    assert output(result)["status"] == "processing"
    assert "octoxlabs reports wait 7 -O ." in result.stderr


def test_create_with_the_defaults(mocked: responses.RequestsMock) -> None:
    expected_item = {"title": "T", "template": "query_report", "report_format": "csv", "inventory": "devices"}
    mocked.post(REPORTS_URL, match=body({"title": "T", "items": [expected_item]}), status=201, json=report(status=1))

    result = run("reports", "create", "-t", "T", "--format", "csv", "-o", "table")

    assert "Making report 7: Linux" in result.stdout


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["-O", "."], "saving the report needs --wait"),
        (["--template", "group_by"], "the group_by template needs --group-by FIELD"),
        (["--format", "docx"], "'docx' is not one of"),
        (["-i", "spaceships"], "unknown inventory spaceships"),
    ],
)
def test_create_usage_errors(arguments: list[str], message: str) -> None:
    result = run("reports", "create", "-t", "T", "--format", "csv", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


@pytest.mark.parametrize(
    ("arguments", "inventory", "options"),
    [
        ([], "cryptographies", None),
        (["-i", "pqc"], "cryptographies", ["cryptographies"]),
        (["-i", "certificates"], "certificates", ["certificates"]),
        (["-i", "certificates", "-i", "pqc"], "cryptographies", ["cryptographies", "certificates"]),
        (["-i", "certificates,pqc,pqc"], "cryptographies", ["cryptographies", "certificates"]),
    ],
)
def test_create_a_cbom_of_some_inventories(
    mocked: responses.RequestsMock, arguments: list[str], inventory: str, options: list[str] | None
) -> None:
    expected_item: dict[str, Any] = {"title": "T", "template": "cbom", "report_format": "json", "inventory": inventory}
    if options is not None:
        expected_item["options"] = {"inventories": options}
    mocked.post(REPORTS_URL, match=body({"title": "T", "items": [expected_item]}), status=201, json=report(status=1))

    result = run("reports", "create", "-t", "T", "--format", "json", "--template", "cbom", *arguments)

    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--template", "cbom", "-i", "pqc,devices"], "a cbom report holds pqc and certificates, not devices"),
        (["-i", "devices", "-i", "users"], "only the cbom template takes several inventories"),
    ],
)
@pytest.mark.parametrize("command", [["create"], ["schedules", "create", "--weekly", "mon", "--at", "06:00"]])
def test_inventories_a_report_cannot_take(command: list[str], arguments: list[str], message: str) -> None:
    result = run("reports", *command, "-t", "T", "--format", "json", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


def test_create_waits_and_saves(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.post(REPORTS_URL, status=201, json=report(status=1))
    mocked.get(f"{REPORTS_URL}/7", json=report(status=1))
    mocked.get(f"{REPORTS_URL}/7", json=report())
    zip_answer(mocked)

    result = run("reports", "create", "-t", "T", "--format", "csv", "--wait", "-O", str(tmp_path))

    assert output(result)["status"] == "done"
    assert (tmp_path / "linux_7.zip").read_bytes() == ZIP
    assert f"Saved report 7 to {tmp_path / 'linux_7.zip'}" in error_text(result)


def test_wait_for_a_failed_report(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(status=3))
    folder = tmp_path / "reports"
    folder.mkdir()

    result = run("reports", "wait", "7", "-O", str(folder))

    assert result.exit_code == ExitCode.JOB_FAILED
    assert "Report 7 ended with the status failed" in result.stderr
    assert list(folder.iterdir()) == []


def test_wait_for_a_partial_report_saves_what_was_made(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(status=4))
    zip_answer(mocked)

    result = run("reports", "wait", "7", "-O", str(tmp_path / "out.zip"))

    assert result.exit_code == ExitCode.JOB_FAILED
    assert "The files that were made can be downloaded" in result.stderr
    assert (tmp_path / "out.zip").read_bytes() == ZIP


def test_wait_times_out(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(status=1))

    result = run("reports", "wait", "7", "--wait-timeout", "1")

    assert result.exit_code == ExitCode.WAIT_TIMEOUT
    assert "octoxlabs reports wait 7" in result.stderr


def test_wait_writes_the_file_to_standard_output(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report())
    zip_answer(mocked)

    result = run("reports", "wait", "7", "-O", "-")

    assert result.exit_code == 0
    assert result.stdout_bytes == ZIP


# -- Downloading and deleting ---------------------------------------------------------------------------------------


def test_download_into_the_current_directory(
    mocked: responses.RequestsMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    zip_answer(mocked)

    result = run("reports", "download", "7")

    assert result.exit_code == 0, result.stderr
    assert (tmp_path / "linux_7.zip").read_bytes() == ZIP


def test_download_does_not_replace_a_file(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    zip_answer(mocked)
    zip_answer(mocked)
    target = tmp_path / "out.zip"
    target.write_bytes(b"old")

    refused = run("reports", "download", "7", "-O", str(target))
    replaced = run("reports", "download", "7", "-O", str(target), "--force")

    assert refused.exit_code == ExitCode.USAGE
    assert f"{target} is there already" in error_text(refused)
    assert replaced.exit_code == 0
    assert target.read_bytes() == ZIP


def test_download_to_a_terminal_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    class Terminal:
        @staticmethod
        def isatty() -> bool:
            return True

    monkeypatch.setattr(reports, "sys", type("Sys", (), {"stdout": Terminal()}))

    result = run("reports", "download", "7", "-O", "-")

    assert result.exit_code == ExitCode.USAGE
    assert "it is not written to a terminal" in result.stderr


def test_download_of_a_report_without_a_file(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.get(f"{DOWNLOAD_URL}/7", status=404, json={"detail": "Not Found"})

    result = run("reports", "download", "7", "-O", str(tmp_path))

    assert result.exit_code == ExitCode.NOT_FOUND


def test_delete(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report())
    mocked.get(f"{REPORTS_URL}/8", json=report(8))
    deleted = [mocked.delete(f"{REPORTS_URL}/{report_id}", status=204) for report_id in (7, 8)]

    assert output(run("reports", "delete", "7", "8", "7", "--yes")) == {"deleted": [7, 8]}
    assert [call.call_count for call in deleted] == [1, 1]


def test_delete_asks_first(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{REPORTS_URL}/7", json=report())

    result = run("reports", "delete", "7", stdin="n\n")

    assert result.exit_code != 0
    assert "Delete the report 7 (Linux)?" in result.output


def test_delete_an_initial_report(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(is_initial=True))
    mocked.delete(
        f"{REPORTS_URL}/7",
        status=400,
        json={"detail": "The initial report of a schedule cannot be deleted. Delete the schedule instead."},
    )

    result = run("reports", "delete", "7", "--yes")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "Delete the schedule instead" in result.stderr


# -- Schedules ------------------------------------------------------------------------------------------------------


SCHEDULE = {
    "id": 3,
    "name": "Weekly Linux",
    "enabled": True,
    "schedule_type": "weekly",
    "days": "1,3",
    "start_time": "09:30:00",
    "initial_report": 7,
    "queries_names": ["Linux"],
}


@pytest.mark.parametrize(
    ("fields", "when"),
    [
        ({}, "mon,wed at 09:30"),
        ({"schedule_type": "monthly", "days": "1"}, "first mon of the month at 09:30"),
        ({"schedule_type": "interval_weeks", "days": "5", "interval_weeks": 2}, "every 2 weeks on fri at 09:30"),
        ({"start_time": None, "days": "*"}, "sun,mon,tue,wed,thu,fri,sat at"),
    ],
)
def test_schedules_get(mocked: responses.RequestsMock, fields: dict[str, Any], when: str) -> None:
    mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE | fields)

    got = output(run("reports", "schedules", "get", "3"))

    assert got["when"] == when


def test_schedules_list(mocked: responses.RequestsMock) -> None:
    mocked.get(
        SCHEDULES_URL,
        match=[matchers.query_param_matcher({"search": "linux", "page": "1", "size": "20"})],
        json=page(SCHEDULE),
    )

    result = run("reports", "schedules", "list", "-s", "linux", "-o", "table")

    assert result.exit_code == 0
    assert "Weekly Linux" in result.stdout


def test_download_to_a_path_that_cannot_be_written(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    zip_answer(mocked)
    target = tmp_path / "missing" / "out.zip"

    result = run("reports", "download", "7", "-O", str(target))

    assert result.exit_code == ExitCode.ERROR
    assert f"Could not save report 7 to {target}" in error_text(result)
    assert "Traceback" not in result.output + result.stderr


# -- Mail, several downloads and writing schedules ------------------------------------------------------------------


def test_create_mails_the_report(mocked: responses.RequestsMock) -> None:
    expected_item = {"title": "T", "template": "query_report", "report_format": "csv", "inventory": "devices"}
    mocked.post(
        REPORTS_URL,
        match=body(
            {
                "title": "T",
                "items": [expected_item],
                "mail_recipient": ["a@x.io", "b@x.io"],
                "mail_cc_recipient": ["c@x.io"],
                "mail_subject": "S",
                "mail_body": "B",
            }
        ),
        status=201,
        json=report(status=1),
    )

    result = run(
        "reports", "create", "-t", "T", "--format", "csv", "--to", "a@x.io, b@x.io", "--cc", "c@x.io",
        "--subject", "S", "--body", "B",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr


def test_a_copy_needs_a_recipient() -> None:
    result = run("reports", "create", "-t", "T", "--format", "csv", "--cc", "c@x.io")

    assert result.exit_code == ExitCode.USAGE
    assert "--cc needs --to" in result.stderr


def test_download_several_reports_as_one_zip(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report())
    mocked.get(f"{REPORTS_URL}/8", json=report(8, status=4))
    mocked.get(f"{REPORTS_URL}/9", json=report(9, status=1))
    mocked.post(
        f"{DOWNLOAD_URL}/bulk",
        body=ZIP,
        headers={"Content-Disposition": "attachment; filename=octoxlabs-reports-1a2b.zip"},
        match=body({"report_ids": [7, 8]}),
    )

    result = run("reports", "download", "7", "8", "9", "7", "-O", str(tmp_path))

    assert result.exit_code == 0, result.stderr
    assert (tmp_path / "octoxlabs-reports-1a2b.zip").read_bytes() == ZIP
    assert "Report 9 is processing; it is left out" in result.stderr
    assert "Saved reports 7, 8 to" in result.stderr


def test_download_waits_for_each_report(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(status=1))
    mocked.get(f"{REPORTS_URL}/7", json=report())
    mocked.get(f"{REPORTS_URL}/8", json=report(8, status=3))
    mocked.get(f"{DOWNLOAD_URL}/7", body=ZIP, headers={"Content-Disposition": "attachment; filename=linux.zip"})

    result = run("reports", "download", "7", "8", "--wait", "-O", str(tmp_path))

    assert result.exit_code == ExitCode.JOB_FAILED
    assert (tmp_path / "linux.zip").read_bytes() == ZIP
    assert "Report 8 is failed; it is left out" in result.stderr
    assert "Not every report was made: 8 (failed)" in result.stderr


def test_download_when_none_is_ready(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(status=1))
    mocked.get(f"{REPORTS_URL}/8", json=report(8, status=3))

    result = run("reports", "download", "7", "8")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "None of the reports has a file yet" in result.stderr
    assert "--wait" in result.stderr


def test_download_waits_and_runs_out_of_time(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report(status=1))

    result = run("reports", "download", "7", "--wait", "--wait-timeout", "1")

    assert result.exit_code == ExitCode.WAIT_TIMEOUT
    assert "octoxlabs reports wait 7" in result.stderr


def test_several_reports_to_standard_output(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{REPORTS_URL}/7", json=report())
    mocked.get(f"{REPORTS_URL}/8", json=report(8))
    mocked.post(f"{DOWNLOAD_URL}/bulk", body=ZIP)

    result = run("reports", "download", "7", "8", "-O", "-")

    assert (result.exit_code, result.stdout_bytes) == (0, ZIP)


def test_several_reports_to_a_terminal_or_a_bad_path(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    existing = tmp_path / "all.zip"
    existing.write_bytes(b"mine")
    for _ in range(3):
        mocked.get(f"{REPORTS_URL}/7", json=report())
        mocked.get(f"{REPORTS_URL}/8", json=report(8))
    mocked.post(f"{DOWNLOAD_URL}/bulk", body=ZIP)
    mocked.post(f"{DOWNLOAD_URL}/bulk", body=ZIP)

    kept = run("reports", "download", "7", "8", "-O", str(existing))
    missing = run("reports", "download", "7", "8", "-O", str(tmp_path / "no" / "x.zip"))

    class Terminal:
        @staticmethod
        def isatty() -> bool:
            return True

    monkeypatch.setattr(reports, "sys", type("Sys", (), {"stdout": Terminal()}))
    terminal = run("reports", "download", "7", "8", "-O", "-")

    assert (kept.exit_code, existing.read_bytes()) == (ExitCode.USAGE, b"mine")
    assert missing.exit_code == ExitCode.ERROR
    assert "Could not save reports 7, 8" in missing.stderr
    assert terminal.exit_code == ExitCode.USAGE


def test_schedule_create(mocked: responses.RequestsMock) -> None:
    expected_item = {
        "title": "Linux",
        "template": "query_report",
        "report_format": "csv",
        "inventory": "devices",
        "temporary_query": "OS.Type = Linux",
    }
    mocked.post(
        REPORTS_URL,
        match=body(
            {
                "title": "Linux",
                "items": [expected_item],
                "mail_recipient": ["soc@x.io"],
                "new_schedule": {
                    "name": "Linux",
                    "schedule_type": "weekly",
                    "days": "1,4",
                    "start_time": "09:00:00",
                    "interval_weeks": None,
                },
            }
        ),
        status=201,
        json=report(schedule=3, is_initial=True),
    )
    mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE)

    result = run(
        "reports", "schedules", "create", "-t", "Linux", "--format", "csv", "--query", "OS.Type = Linux",
        "--weekly", "thu,mon", "--at", "09:00", "--to", "soc@x.io", "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Scheduled 3: Weekly Linux\n"
    assert "Its initial report 7 is being made now" in result.stderr


@pytest.mark.parametrize(
    ("timing", "expected"),
    [
        (["--every-weeks", "2", "--on", "fri"], {"schedule_type": "interval_weeks", "days": "5", "interval_weeks": 2}),
        (["--monthly", "first-mon"], {"schedule_type": "monthly", "days": "1", "interval_weeks": None}),
    ],
)
def test_schedule_create_other_timings(
    mocked: responses.RequestsMock, timing: list[str], expected: dict[str, Any]
) -> None:
    mocked.post(REPORTS_URL, status=201, json=report(schedule=3))
    mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE)

    result = run("reports", "schedules", "create", "-t", "T", "--format", "pdf", "--at", "06:00", *timing)

    assert result.exit_code == 0, result.stderr
    sent_body = mocked.calls[1].request.body
    assert isinstance(sent_body, (str, bytes))
    sent = json.loads(sent_body)["new_schedule"]
    assert sent | expected == sent


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "give --weekly DAYS, --every-weeks N --on DAY, or --monthly DAY"),
        (["--weekly", "mon", "--monthly", "mon"], "give one of --weekly, --every-weeks and --monthly"),
        (["--weekly", "someday"], "someday is not a day"),
        (["--on", "mon"], "--on goes with --every-weeks"),
        (["--every-weeks", "2"], "--every-weeks needs --on DAY"),
        (["--every-weeks", "2", "--on", "mon,tue"], "is more than one day"),
        (["--monthly", "funday"], "funday is not a day"),
        (["--weekly", "mon", "--at", "9 o'clock"], "is not a time of day"),
    ],
)
def test_schedule_create_usage_errors(arguments: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    at = [] if "--at" in arguments else ["--at", "09:00"]

    result = run("reports", "schedules", "create", "-t", "T", "--format", "csv", *at, *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_schedule_update(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE)
    mocked.put(
        f"{SCHEDULES_URL}/3",
        json=SCHEDULE,
        match=body(
            {
                "name": "New",
                "schedule_type": "weekly",
                "days": "1,2,3,4,5",
                "start_time": "07:00:00",
                "interval_weeks": None,
                "enabled": True,
            }
        ),
    )

    result = run("reports", "schedules", "update", "3", "--name", "New", "--at", "07:00", "--weekly", "weekdays")

    assert result.exit_code == 0, result.stderr


def test_schedule_update_needs_a_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("reports", "schedules", "update", "3")

    assert result.exit_code == ExitCode.USAGE
    assert "give at least one thing to change" in result.stderr


def test_schedules_enable_and_disable(mocked: responses.RequestsMock) -> None:
    for value in (False, True):
        mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE)
        mocked.put(
            f"{SCHEDULES_URL}/3",
            json=SCHEDULE,
            match=[matchers.json_params_matcher({"enabled": value}, strict_match=False)],
        )

    disabled = run("reports", "schedules", "disable", "3", "3", "-o", "table")
    enabled = run("reports", "schedules", "enable", "3")

    assert disabled.stdout == "Disabled 3\n"
    assert json.loads(enabled.stdout) == {"enabled": True, "schedules": [3]}


def test_schedules_delete(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE)
    mocked.delete(f"{SCHEDULES_URL}/3", status=204)
    mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE)

    deleted = run("reports", "schedules", "delete", "3", "--yes")
    asked = run("reports", "schedules", "delete", "3")

    assert json.loads(deleted.stdout) == {"deleted": [3]}
    assert asked.exit_code == ExitCode.USAGE
    assert "Deleting schedules needs a confirmation" in asked.stderr


def test_schedule_runs(mocked: responses.RequestsMock) -> None:
    mocked.get(
        REPORTS_URL,
        json=page(report(9, parent=7), report(schedule=3, is_initial=True)),
        match=[matchers.query_param_matcher({"schedule": "3", "page": "1", "size": "20"})],
    )

    result = run("reports", "schedules", "runs", "3")

    assert [item["id"] for item in json.loads(result.stdout)] == [9, 7]


def test_schedule_update_keeps_the_time(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{SCHEDULES_URL}/3", json=SCHEDULE)
    mocked.put(
        f"{SCHEDULES_URL}/3",
        json=SCHEDULE,
        match=[
            matchers.json_params_matcher(
                {"schedule_type": "monthly", "days": "2", "start_time": "09:30:00"}, strict_match=False
            )
        ],
    )

    assert run("reports", "schedules", "update", "3", "--monthly", "tue").exit_code == 0
