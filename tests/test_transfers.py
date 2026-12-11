"""``octoxlabs export`` and ``octoxlabs import``."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import responses
from octoxlabs.resources import transfers as sdk_transfers
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.commands import transfers
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

EXPORT_URL = f"{BASE_URL}/export-import/export"
IMPORT_URL = f"{BASE_URL}/export-import/import"
STATUS_URL = f"{BASE_URL}/export-import/import/status"
QUERIES_URL = f"{BASE_URL}/queries/queries"
QUERY = {"id": "q-1", "name": "Linux", "text": "OS.Type = Linux", "type": 1, "used_queries": []}
EXPORT = {"export_type": "queries", "results": [QUERY]}


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter(range(1000))
    monkeypatch.setattr("octoxlabs._waiting.time.sleep", lambda seconds: None)
    monkeypatch.setattr("octoxlabs._waiting.time.monotonic", lambda: float(next(clock)))


def job(status: str = "completed", **fields: Any) -> dict[str, Any]:
    return {
        "job_id": "j1",
        "status": status,
        "phase": "creating",
        "total_rows": 1,
        "processed_rows": 1 if status != "processing" else 0,
        "successful": 1 if status == "completed" else 0,
        "failed": 0,
        "errors": [],
        "started_at": "2026-12-10T10:00:00+03:00",
        "completed_at": None,
        "progress": 100.0,
    } | fields


def queries(*items: dict[str, Any]) -> dict[str, Any]:
    return {"count": len(items), "next": None, "previous": None, "results": list(items)}


def sent(mocked: responses.RequestsMock, index: int) -> bytes:
    body = mocked.calls[index].request.body
    assert isinstance(body, bytes | str)
    return body.encode() if isinstance(body, str) else body


def output(result: Any) -> Any:
    assert result.exit_code == 0, result.output + result.stderr
    return json.loads(result.stdout)


def error_text(result: Any) -> str:
    return " ".join(re.sub(r"[│╭╮╰╯─]", " ", result.stderr).split())


@pytest.fixture
def export_file(tmp_path: Path) -> Path:
    path = tmp_path / "queries.json"
    path.write_text(json.dumps(EXPORT))
    return path


# -- export -----------------------------------------------------------------------------------------------------------


def test_export_to_the_current_directory(
    mocked: responses.RequestsMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    sent = {
        "export_type": "report_schedules",
        "include_asset_ids": True,
        "enable_tag_export": False,
        "export_ids": [3, "a-b"],
    }
    mocked.post(
        EXPORT_URL,
        body=json.dumps({"export_type": "report_schedules", "results": [{}, {}]}),
        headers={"Content-Disposition": "attachment; filename=report_schedules-2026.json"},
        match=[matchers.json_params_matcher(sent, strict_match=True)],
    )

    result = run(
        "export", "report-schedules", "--id", "3", "--id", "a-b", "--with-asset-ids", "--no-tags", "-o", "json"
    )

    assert output(result) == {"kind": "report-schedules", "count": 2, "file": "report_schedules-2026.json"}
    assert (tmp_path / "report_schedules-2026.json").exists()


def test_export_summary_and_a_file_that_is_there(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    target = tmp_path / "out.json"
    target.write_text("old")
    mocked.post(EXPORT_URL, body=json.dumps(EXPORT))

    refused = run("export", "queries", "-O", str(target))
    replaced = run("export", "queries", "-O", str(target), "--force", "-o", "table")

    assert refused.exit_code == ExitCode.USAGE
    assert "is there already" in refused.stderr
    assert replaced.exit_code == 0
    assert f"Exported queries (1 record) to {target}" in replaced.stdout


def test_export_to_a_path_it_cannot_write(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.post(EXPORT_URL, body=json.dumps(EXPORT))

    result = run("export", "queries", "-O", str(tmp_path / "missing" / "dir" / "out.json"))

    assert result.exit_code == ExitCode.ERROR
    assert "Could not save the export" in result.stderr


def test_export_to_standard_output(mocked: responses.RequestsMock) -> None:
    mocked.post(EXPORT_URL, body=json.dumps(EXPORT))

    result = run("export", "queries", "-O", "-")

    assert result.exit_code == 0
    assert json.loads(result.stdout) == EXPORT


def test_export_of_an_unknown_kind() -> None:
    result = run("export", "spaceships")

    assert result.exit_code == ExitCode.USAGE


# -- import -----------------------------------------------------------------------------------------------------------


def test_preview_lists_the_queries_it_replaces(mocked: responses.RequestsMock, export_file: Path) -> None:
    mocked.get(QUERIES_URL, json=queries(QUERY, QUERY | {"id": "q-9", "name": "Other"}))

    result = run("import", str(export_file), "--preview", "-o", "json")

    assert output(result) == {
        "kind": "queries",
        "count": 1,
        "size": export_file.stat().st_size,
        "replaces_queries": [{"id": "q-1", "name": "Linux"}],
    }


def test_preview_as_a_table(tmp_path: Path) -> None:
    path = tmp_path / "tags.json"
    path.write_text(json.dumps({"export_type": "report_schedules", "results": [{}, {}]}))

    result = run("import", str(path), "--preview", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "report-schedules: 2 records" in result.stdout


def test_preview_with_replaced_queries_as_a_table(mocked: responses.RequestsMock, export_file: Path) -> None:
    mocked.get(QUERIES_URL, json=queries(QUERY))

    result = run("import", str(export_file), "--preview", "-o", "table")

    assert "queries: 1 record," in result.stdout
    assert "replaces 1 saved query here" in result.stdout


def test_import_that_replaces_queries_needs_yes(mocked: responses.RequestsMock, export_file: Path) -> None:
    mocked.get(QUERIES_URL, json=queries(QUERY))

    result = run("import", str(export_file))

    assert result.exit_code == ExitCode.USAGE
    assert "Replacing saved queries needs a confirmation" in result.stderr


def test_import_asks_before_replacing(
    mocked: responses.RequestsMock, export_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    many = [QUERY | {"id": f"q-{index}", "name": f"Q{index}"} for index in range(7)]
    path = export_file.parent / "many.json"
    path.write_text(json.dumps({"export_type": "queries", "results": many}))
    mocked.get(QUERIES_URL, json=queries(*many))

    result = run("import", str(path), stdin="n\n")

    assert result.exit_code != 0
    assert "Importing replaces 7 saved queries here: Q0, Q1, Q2, Q3, Q4, …. Go on?" in " ".join(result.output.split())


def test_import_with_yes_and_wait(mocked: responses.RequestsMock, export_file: Path) -> None:
    mocked.get(QUERIES_URL, json=queries(QUERY))
    mocked.post(IMPORT_URL, status=202, json={"job_id": "j1", "message": "Import started."})
    mocked.get(f"{STATUS_URL}/j1", status=404, json={"detail": "Job not found or expired."})
    mocked.get(f"{STATUS_URL}/j1", json=job("processing"))
    mocked.get(f"{STATUS_URL}/j1", json=job())

    result = run("import", str(export_file), "--yes", "--wait", "-o", "json")

    data = output(result)
    assert (data["job_id"], data["status"], data["successful"]) == ("j1", "completed", 1)
    assert "Importing queries (1 record): job j1" in result.stderr


def test_import_without_wait(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    path = tmp_path / "notes"
    path.write_text(json.dumps({"export_type": "notes", "results": []}))
    mocked.post(IMPORT_URL, status=202, json={"job_id": "j1"})

    result = run("import", str(path), "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "Import j1: processing, 0 of 0 created" in result.stdout
    assert "Follow it with: octoxlabs import --status j1 --wait" in result.stderr
    assert b'filename="notes.json"' in sent(mocked, 1)


def test_import_from_standard_input_in_chunks(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sdk_transfers, "CHUNK_SIZE", 20)
    content = json.dumps({"export_type": "notes", "results": []})
    mocked.post(f"{BASE_URL}/upload/initiate", json={"upload_id": "u1"})
    for _ in range(2):
        mocked.post(f"{BASE_URL}/upload/chunk", json={"received": True})
    mocked.post(IMPORT_URL, status=202, json={"job_id": "j1"})
    mocked.get(f"{STATUS_URL}/j1", json=job(total_rows=0, successful=0))

    result = run("import", "-", "--wait", "-o", "json", stdin=content)

    assert output(result)["status"] == "completed"
    assert json.loads(sent(mocked, 1))["filename"] == "import.json"


def test_import_that_fails(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    path = tmp_path / "notes.json"
    path.write_text(json.dumps({"export_type": "notes", "results": [{}]}))
    mocked.post(IMPORT_URL, status=202, json={"job_id": "j1"})
    mocked.get(f"{STATUS_URL}/j1", json=job("failed", errors=["Import failed: bad"]))

    result = run("import", str(path), "--wait")

    assert result.exit_code == ExitCode.JOB_FAILED
    assert "Import j1 failed: Import failed: bad" in result.stderr
    assert "The errors field lists why" in result.stderr


def test_import_that_leaves_records_out(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{STATUS_URL}/j1", json=job(total_rows=3, successful=1, failed=2))

    result = run("import", "--status", "j1")

    assert result.exit_code == ExitCode.JOB_FAILED
    assert "Import j1 did not create 2 records" in result.stderr
    assert "Hint" not in result.stderr


def test_import_status(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{STATUS_URL}/j1", json=job())

    assert output(run("import", "--status", "j1", "-o", "json"))["status"] == "completed"


def test_import_warns_about_inactive_users(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{STATUS_URL}/j1", json=job(inactive_users=2))

    result = run("import", "--status", "j1", "-o", "json")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["inactive_users"] == 2
    assert "2 imported users are inactive" in result.stderr


def test_import_status_waits(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{STATUS_URL}/j1", json=job("processing"))
    mocked.get(f"{STATUS_URL}/j1", json=job("processing"))

    result = run("import", "--status", "j1", "--wait", "--wait-timeout", "1")

    assert result.exit_code == ExitCode.WAIT_TIMEOUT
    assert "octoxlabs import --status j1 --wait" in error_text(result)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{not json", "is not a JSON file"),
        ('{"a": 1}', "is not an export: an export holds only export_type and results"),
    ],
)
def test_import_checks_the_file(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(content)

    result = run("import", str(path))

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


def test_import_of_a_file_too_large(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transfers, "MAX_IMPORT_SIZE", 5)
    path = tmp_path / "big.json"
    path.write_text(json.dumps(EXPORT))

    result = run("import", str(path))

    assert result.exit_code == ExitCode.USAGE
    assert "larger than 50 MB" in error_text(result)


def test_import_of_a_file_it_cannot_read(tmp_path: Path) -> None:
    result = run("import", str(tmp_path / "missing.json"))

    assert result.exit_code == ExitCode.USAGE
    assert "Could not read" in result.stderr


@pytest.mark.parametrize("args", [(), ("x.json", "--status", "j1")])
def test_import_needs_a_file_or_a_status(args: tuple[str, ...]) -> None:
    result = run("import", *args)

    assert result.exit_code == ExitCode.USAGE
    assert "give a FILE to import, or --status JOB_ID" in error_text(result)


def test_kinds_match_the_sdk() -> None:
    assert [kind.value.replace("-", "_") for kind in transfers.ExportType] == list(sdk_transfers.EXPORT_TYPES)


def test_records_wording() -> None:
    assert transfers._records(1) == "1 record"
    assert transfers._records(0) == "0 records"
