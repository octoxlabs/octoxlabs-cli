"""``octoxlabs cases``: cases, their items and comments, labels, rules and teams."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

CASES_URL = f"{BASE_URL}/cases/cases"
LABELS_URL = f"{BASE_URL}/cases/labels"
RULES_URL = f"{BASE_URL}/cases/rules"
TEAMS_URL = f"{BASE_URL}/users/teams"
USERS_URL = f"{BASE_URL}/users/users"
QUERIES_URL = f"{BASE_URL}/queries/queries"
ME_URL = f"{BASE_URL}/api/me"
ADMIN = {"id": 1, "username": "admin", "first_name": "Ada", "last_name": "Admin"}
JOB_ID = "ab" * 16


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    """Answer the token exchange in the tests that reach the server."""
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


def server(request: pytest.FixtureRequest) -> responses.RequestsMock:
    """The mocked server, for a test that reaches it only with some of its parameters."""
    request.getfixturevalue("token_exchange")
    mocked: responses.RequestsMock = request.getfixturevalue("mocked")
    return mocked


def case(case_id: int = 12, **fields: Any) -> dict[str, Any]:
    return {
        "id": case_id,
        "key": f"OCM-{case_id}",
        "title": "Patch the web servers",
        "description": "<p>Before <b>Friday</b></p><ul><li>web-01</li><li>web-02</li></ul>",
        "status": "in_progress",
        "priority": 3,
        "assignee": ADMIN,
        "team": {"id": 4, "name": "SOC"},
        "due_date": "2027-01-31",
        "labels": [{"id": 2, "name": "prod", "color": "#64748B"}],
        "progress": {"resolved": 1, "total": 3},
        "asset_count": 3,
        "related_cases": [{"id": 13, "key": "OCM-13"}],
        "user": ADMIN,
        "created_at": "2026-12-09T10:00:00Z",
        "updated_at": "2026-12-09T11:00:00Z",
        **fields,
    }


def page(*results: Any, count: int | None = None) -> dict[str, Any]:
    return {"count": len(results) if count is None else count, "results": list(results)}


def body(expected: dict[str, Any]) -> list[Any]:
    return [matchers.json_params_matcher(expected, strict_match=True)]


def params(expected: dict[str, str]) -> list[Any]:
    return [matchers.query_param_matcher(expected)]


def error_text(result: Any) -> str:
    """Standard error without the box Typer draws around usage errors, as one line."""
    return " ".join(re.sub(r"[│╭╮╰╯─]", " ", result.stderr).split())


def output(result: Any) -> Any:
    assert result.exit_code == 0, result.output + result.stderr
    return json.loads(result.stdout)


TEAM = {"id": 4, "name": "SOC", "email": "", "parent": None, "lead": ADMIN, "members": [ADMIN], "member_count": 1}
LABEL = {"id": 2, "name": "prod", "color": "#64748B", "case_count": 3}


def team_lookup(mocked: responses.RequestsMock) -> None:
    mocked.get(TEAMS_URL, match=params({"search": "SOC", "page": "1", "size": "500"}), json=page(TEAM))


def me(mocked: responses.RequestsMock) -> None:
    mocked.get(ME_URL, json={"id": 1, "username": "admin"})


# -- Listing and reading --------------------------------------------------------------------------------------------


def test_list_with_filters(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.get(LABELS_URL, match=params({"search": "prod", "page": "1", "size": "500"}), json=page(LABEL))
    mocked.get(
        USERS_URL, match=params({"search": "ali", "page": "1", "size": "500"}), json=page({"id": 7, "username": "ali"})
    )
    expected = {
        "status": "todo,in_progress",
        "priority": "3,4",
        "assignee": "7,none",
        "assignee_scope": "me",
        "team": "4",
        "labels": "2",
        "is_open": "true",
        "search": "web",
        "page": "1",
        "size": "1",
    }
    mocked.get(CASES_URL, match=params(expected), json=page(case(), count=30))

    result = run(
        "cases", "list", "--status", "todo,in_progress", "--priority", "high", "--priority", "CRITICAL",
        "--assignee", "ali,none", "--mine", "--team", "SOC", "--label", "prod", "--open", "-s", "web", "--limit", "1",
    )  # fmt: skip

    [listed] = output(result)
    assert (listed["key"], listed["status"], listed["priority"], listed["team"]) == (
        "OCM-12",
        "in_progress",
        "high",
        "SOC",
    )
    assert listed["progress"] == "1/3"
    assert "Showing 1 of 30 cases" in result.stderr


@pytest.mark.parametrize(
    ("option", "value", "message"),
    [("--status", "open", "the statuses are backlog"), ("--priority", "urgent", "the priorities are low")],
)
def test_list_refuses_unknown_values(option: str, value: str, message: str) -> None:
    result = run("cases", "list", option, value)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_list_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(CASES_URL, json=page(case(due_date=None, progress={"resolved": 0, "total": 0})))

    result = run("cases", "list", "-o", "table")

    assert result.exit_code == 0
    assert "OCM-12" in result.stdout


def test_get_shows_the_description_as_text(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12", json=case())

    result = run("cases", "get", "OCM-12", "-o", "table")

    assert result.exit_code == 0
    assert "Before Friday" in result.stdout
    assert "- web-01" in result.stdout
    assert "<p>" not in result.stdout


def test_get_as_json_keeps_the_html(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12", json=case())

    got = output(run("cases", "get", "12"))

    assert got["description"].startswith("<p>Before <b>Friday</b>")
    assert got["related_cases"] == ["OCM-13"]


def test_get_refuses_a_bad_key() -> None:
    result = run("cases", "get", "ABC-1")

    assert result.exit_code != 0
    assert "not a case id or key" in result.stderr


def test_counts(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.get(
        f"{CASES_URL}/counts",
        match=params({"assignee_scope": "me", "team": "4"}),
        json={"backlog": 2, "todo": 1, "done": 0},
    )

    assert output(run("cases", "counts", "--mine", "--team", "SOC")) == {"backlog": 2, "todo": 1, "done": 0}


def test_history(mocked: responses.RequestsMock) -> None:
    entries = [
        {"id": 3, "field": "assignee", "origin": "user", "old_value": ADMIN, "new_value": None, "user": ADMIN},
        {"id": 2, "field": "labels", "origin": "rule", "old_value": [{"name": "a"}, {"name": "b"}], "user": None},
        {"id": 1, "field": "split", "origin": "user", "new_value": {"into": "OCM-13", "items": 1}, "user": ADMIN},
    ]
    mocked.get(f"{CASES_URL}/12/history", json=page(*entries))

    table = run("cases", "history", "OCM-12", "-o", "table")
    rows = output(run("cases", "history", "OCM-12"))

    assert table.exit_code == 0
    assert "into: OCM-13, items: 1" in table.stdout
    assert "a, b" in table.stdout
    assert rows[1]["user"] == "rule"
    assert rows[0]["old_value"] == ADMIN


# -- Creating -------------------------------------------------------------------------------------------------------


def test_create_from_devices(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    me(mocked)
    mocked.get(LABELS_URL, json=page(LABEL))
    expected = {
        "title": "Patch",
        "description": "<p>Line one<br>line &lt;two&gt;</p><p>Two</p>",
        "status": "todo",
        "priority": 4,
        "assignee": 1,
        "team": 4,
        "due_date": "2027-01-31",
        "labels": [2],
        "source": {"inventory": 1, "asset_ids": ["web-01", "web-02"]},
        "mode": "single",
    }
    mocked.post(CASES_URL, match=body(expected), status=201, json=case())

    result = run(
        "cases", "create", "-t", "Patch", "--team", "SOC", "--assignee", "me", "--priority", "critical",
        "--status", "todo", "--due", "2027-01-31", "--label", "prod", "--devices", "web-01,web-02",
        "--devices", "web-01", "--description", "Line one\nline <two>\n\n\nTwo\n", "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert "Created OCM-12: Patch the web servers" in result.stdout


def test_create_reads_records_and_the_description_from_standard_input(mocked: responses.RequestsMock) -> None:
    lines = "\n".join([json.dumps({"Hostname": "web-01"}), "", "web-02", json.dumps({"Hostname": "web-01"})])
    expected = {
        "title": "Patch",
        "assignee": 7,
        "source": {"inventory": 1, "asset_ids": ["web-01", "web-02"]},
        "mode": "per_target",
    }
    mocked.get(f"{USERS_URL}/7", json={"id": 7, "username": "ali"})
    mocked.post(CASES_URL, match=body(expected), status=201, json=[case(20), case(21)])

    rows = output(
        run("cases", "create", "-t", "Patch", "--assignee", "7", "--devices", "-", "--per-target", stdin=lines)
    )

    assert [row["key"] for row in rows] == ["OCM-20", "OCM-21"]


def test_create_tells_how_many_cases_it_made(mocked: responses.RequestsMock) -> None:
    mocked.post(CASES_URL, status=201, json=[case(20), case(21)])

    result = run("cases", "create", "-t", "Patch", "--per-owner", "--query", "x", "-o", "table")

    assert result.exit_code == 0
    assert "Created 2 cases" in result.stderr


def test_create_html_from_a_file(mocked: responses.RequestsMock, tmp_path: Any) -> None:
    team_lookup(mocked)
    description = tmp_path / "description.html"
    description.write_text("  <p>Raw <b>HTML</b></p>\n", encoding="utf-8")
    expected = {"title": "T", "team": 4, "description": "<p>Raw <b>HTML</b></p>", "mode": "single"}
    mocked.post(CASES_URL, match=body(expected), status=201, json=case())

    result = run("cases", "create", "-t", "T", "--team", "SOC", "--description-file", str(description), "--html")

    assert result.exit_code == 0, result.stderr


def test_create_from_vulnerabilities_by_query(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    expected = {
        "title": "Critical",
        "team": 4,
        "source": {"inventory": 4, "query_text": "MaxSeverity = Critical"},
        "mode": "single",
    }
    mocked.post(CASES_URL, match=body(expected), status=201, json=case())

    result = run(
        "cases", "create", "-t", "Critical", "--team", "SOC", "--query", "MaxSeverity = Critical",
        "--inventory", "vulnerabilities",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr


def test_create_from_a_saved_query(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.get(f"{QUERIES_URL}/q-1", json={"id": "q-1", "name": "Critical", "type": 4})
    expected = {"title": "T", "team": 4, "source": {"inventory": 4, "query_id": "q-1"}, "mode": "single"}
    mocked.post(CASES_URL, match=body(expected), status=201, json=case())

    assert run("cases", "create", "-t", "T", "--team", "SOC", "-q", "q-1").exit_code == 0


def test_create_refuses_a_saved_query_of_another_inventory(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/q-1", json={"id": "q-1", "name": "Certs", "type": 5})

    result = run("cases", "create", "-t", "T", "--team", "SOC", "-q", "q-1")

    assert result.exit_code == ExitCode.USAGE
    assert "not of the device or vulnerability inventory" in result.stderr


def test_create_from_a_missing_saved_query(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/q-9", status=404, json={"detail": "Not found."})

    result = run("cases", "create", "-t", "T", "--team", "SOC", "-q", "q-9")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No saved query has the id q-9" in result.stderr


def test_dry_run_counts_vulnerability_items(mocked: responses.RequestsMock) -> None:
    answer = {"source_count": 2, "item_count": 5, "target_count": 4, "sample": [{"primary_key": "web-01"}]}
    mocked.post(
        f"{CASES_URL}/resolve-targets",
        match=body({"source": {"inventory": 4, "asset_ids": ["CVE-2024-1", "PT-2"]}}),
        json=answer,
    )

    table = run("cases", "create", "--vulnerabilities", "CVE-2024-1,PT-2", "--dry-run", "-o", "table")

    assert table.exit_code == 0, table.stderr
    assert "2 vulnerabilities → 5 items on 4 devices" in table.stdout


def test_dry_run_with_nothing_to_track(mocked: responses.RequestsMock) -> None:
    answer = {"source_count": 0, "item_count": 0, "target_count": 0, "sample": []}
    mocked.post(f"{CASES_URL}/resolve-targets", json=answer)

    result = run("cases", "create", "--query", "Hostname = nope", "--dry-run", "-o", "table")

    assert "0 devices: no records to track" in result.stdout


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--devices", "a", "--query", "x"], "give only one of --devices"),
        (["--per-target", "--per-owner", "--query", "x"], "either --per-target or --per-owner"),
        (["--dry-run"], "--dry-run counts records"),
        (["--team", "SOC"], "a case needs a title"),
        (["-t", "T", "--per-target", "--team", "SOC"], "--per-target needs records"),
        (["-t", "T"], "a case needs --assignee, --team or both"),
        (["-t", "T", "--team", "SOC", "--due", "friday"], "not a date such as 2027-01-31"),
        (["-t", "T", "--description", "a", "--description-file", "-"], "either --description or --description-file"),
    ],
)
def test_create_usage_errors(request: pytest.FixtureRequest, arguments: list[str], message: str) -> None:
    if "--due" in arguments:
        team_lookup(server(request))

    result = run("cases", "create", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


@pytest.mark.parametrize(
    ("stdin", "message"),
    [
        ("", "No records were given"),
        ("{not json", "is not valid JSON"),
        (json.dumps({"Id": "CVE-1"}), "A record on standard input has no Hostname"),
    ],
)
def test_create_refuses_bad_standard_input(stdin: str, message: str) -> None:
    result = run("cases", "create", "-t", "T", "--assignee", "7", "--devices", "-", stdin=stdin)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_create_reads_vulnerability_ids_from_json_lines(mocked: responses.RequestsMock) -> None:
    expected = {"title": "T", "assignee": 7, "source": {"inventory": 4, "asset_ids": ["CVE-1"]}, "mode": "single"}
    mocked.get(f"{USERS_URL}/7", json={"id": 7, "username": "ali"})
    mocked.post(CASES_URL, match=body(expected), status=201, json=case())

    result = run("cases", "create", "-t", "T", "--assignee", "7", "--vulnerabilities", "-", stdin='{"Id": "CVE-1"}')

    assert result.exit_code == 0, result.stderr


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter(range(1000))
    monkeypatch.setattr("octoxlabs._waiting.time.sleep", lambda seconds: None)
    monkeypatch.setattr("octoxlabs._waiting.time.monotonic", lambda: float(next(clock)))


@pytest.mark.usefixtures("no_sleep")
def test_create_waits_for_a_background_job(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.post(CASES_URL, status=202, json={"job_id": JOB_ID})
    mocked.get(f"{CASES_URL}/jobs/{JOB_ID}", json={"status": "processing"})
    mocked.get(f"{CASES_URL}/jobs/{JOB_ID}", json={"status": "completed", "case_ids": [20, 21]})
    mocked.get(
        CASES_URL, match=params({"key__in": "20,21", "page": "1", "size": "500"}), json=page(case(20), case(21))
    )

    rows = output(run("cases", "create", "-t", "T", "--team", "SOC", "--query", "", "--per-target"))

    assert [row["key"] for row in rows] == ["OCM-20", "OCM-21"]


def test_create_without_waiting(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.post(CASES_URL, status=202, json={"job_id": JOB_ID})

    result = run("cases", "create", "-t", "T", "--team", "SOC", "--query", "", "--no-wait")

    assert output(result) == {"job_id": JOB_ID}
    assert f"octoxlabs cases job {JOB_ID} --wait" in result.stderr


def test_job(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/jobs/{JOB_ID}", json={"status": "failed", "detail": "Boom"})

    assert output(run("cases", "job", JOB_ID)) == {
        "job_id": JOB_ID,
        "status": "failed",
        "case_ids": [],
        "detail": "Boom",
    }


def test_missing_job(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/jobs/{JOB_ID}", status=404, json={"detail": "Not found."})

    result = run("cases", "job", JOB_ID)

    assert result.exit_code == ExitCode.NOT_FOUND
    assert f"No case job has the id {JOB_ID}" in result.stderr


@pytest.mark.usefixtures("no_sleep")
def test_waiting_for_a_failed_job(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/jobs/{JOB_ID}", json={"status": "failed", "detail": "Too many records"})

    result = run("cases", "job", JOB_ID, "--wait")

    assert result.exit_code == ExitCode.JOB_FAILED
    assert "Creating the cases failed: Too many records" in result.stderr


@pytest.mark.usefixtures("no_sleep")
def test_waiting_for_a_job_that_made_no_cases(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/jobs/{JOB_ID}", json={"status": "completed", "case_ids": []})

    assert output(run("cases", "job", JOB_ID, "--wait")) == []


@pytest.mark.usefixtures("no_sleep")
def test_waiting_for_a_job_times_out(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/jobs/{JOB_ID}", json={"status": "processing"})

    result = run("cases", "job", JOB_ID, "--wait", "--wait-timeout", "1")

    assert result.exit_code == ExitCode.WAIT_TIMEOUT
    assert f"octoxlabs cases job {JOB_ID} --wait" in result.stderr


# -- Changing -------------------------------------------------------------------------------------------------------


def test_update(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12", json=case(labels=[{"id": 2, "name": "prod"}, {"id": 3, "name": "old"}]))
    mocked.get(
        LABELS_URL, match=params({"search": "new", "page": "1", "size": "500"}), json=page({"id": 5, "name": "new"})
    )
    expected = {
        "title": "T",
        "description": "<p>d</p>",
        "status": "done",
        "priority": 1,
        "labels": [2, 5],
        "assignee": None,
        "team": None,
        "due_date": None,
    }
    mocked.patch(f"{CASES_URL}/12", match=body(expected), json=case(status="done"))

    result = run(
        "cases", "update", "OCM-12", "-t", "T", "--description", "d", "--status", "done", "--priority", "low",
        "--assignee", "none", "--team", "None", "--due", "none", "--add-label", "new", "--remove-label", "3",
        "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert "Updated OCM-12: done" in result.stdout


def test_update_sets_values(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    me(mocked)
    mocked.patch(f"{CASES_URL}/12", match=body({"assignee": 1, "team": 4, "due_date": "2027-02-01"}), json=case())

    result = run("cases", "update", "12", "--assignee", "me", "--team", "SOC", "--due", "2027-02-01")

    assert result.exit_code == 0, result.stderr


def test_update_needs_a_change() -> None:
    result = run("cases", "update", "OCM-12")

    assert result.exit_code == ExitCode.USAGE
    assert "give at least one option to change" in result.stderr


def test_update_with_an_unknown_label(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12", json=case())
    mocked.get(LABELS_URL, json=page())

    result = run("cases", "update", "OCM-12", "--add-label", "nope")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "octoxlabs cases labels create nope" in result.stderr


def test_delete(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12", json=case())
    mocked.get(f"{CASES_URL}/13", json=case(13))
    deleted = [mocked.delete(f"{CASES_URL}/{case_id}", status=204) for case_id in (12, 13)]

    result = run("cases", "delete", "OCM-12", "13", "12", "--yes")

    assert output(result) == {"deleted": ["OCM-12", "OCM-13"]}
    assert [call.call_count for call in deleted] == [1, 1]


def test_delete_asks_first(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{CASES_URL}/12", json=case())

    result = run("cases", "delete", "OCM-12", stdin="n\n")

    assert result.exit_code != 0
    assert "Delete the case OCM-12 (Patch the web servers)?" in result.output


def test_delete_needs_yes_without_a_terminal(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12", json=case())

    result = run("cases", "delete", "OCM-12")

    assert result.exit_code == ExitCode.USAGE
    assert "--yes" in result.stderr


ITEMS = [
    {"id": 7, "inventory": 1, "primary_key": "web-01", "source_key": "", "is_resolved": False},
    {"id": 8, "inventory": 1, "primary_key": "web-02", "source_key": "CVE-1", "is_resolved": False},
    {"id": 9, "inventory": 1, "primary_key": "web-03", "source_key": "", "missing_since": "2026-12-01T00:00:00Z"},
]


def test_split_by_records(mocked: responses.RequestsMock) -> None:
    me(mocked)
    mocked.get(f"{CASES_URL}/12/items", json=page(*ITEMS))
    mocked.post(
        f"{CASES_URL}/12/split",
        match=body({"assignee": 1, "item_ids": [7, 8]}),
        status=201,
        json={"case": case(12), "created": case(13, progress={"resolved": 0, "total": 2})},
    )

    result = run(
        "cases", "split", "OCM-12", "--assignee", "me", "--item", "web-01,CVE-1", "--item", "8", "-o", "table"
    )

    assert result.exit_code == 0, result.stderr
    assert "Moved 2 items of OCM-12 to OCM-13" in result.stderr


def test_split_by_query(mocked: responses.RequestsMock) -> None:
    me(mocked)
    mocked.post(
        f"{CASES_URL}/12/split",
        match=body({"assignee": 1, "query_text": "Hostname = db*"}),
        status=201,
        json={"case": case(12), "created": case(13)},
    )

    rows = output(run("cases", "split", "12", "--assignee", "me", "--query", "Hostname = db*"))

    assert [row["key"] for row in rows] == ["OCM-12", "OCM-13"]


def test_split_needs_one_selection() -> None:
    result = run("cases", "split", "12", "--assignee", "me")

    assert result.exit_code == ExitCode.USAGE
    assert "give either --item or --query" in result.stderr


def test_split_an_item_the_case_does_not_track(mocked: responses.RequestsMock) -> None:
    me(mocked)
    mocked.get(f"{CASES_URL}/12/items", json=page(*ITEMS))

    result = run("cases", "split", "12", "--assignee", "me", "--item", "db-01")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No item of 12 tracks db-01" in result.stderr


# -- Items and comments ---------------------------------------------------------------------------------------------


def test_items_list(mocked: responses.RequestsMock) -> None:
    mocked.get(
        f"{CASES_URL}/12/items",
        match=params({"search": "web", "is_resolved": "false", "page": "1", "size": "20"}),
        json=page(*ITEMS),
    )

    rows = output(run("cases", "items", "list", "OCM-12", "--open", "-s", "web"))

    assert [(row["record"], row["vulnerability"], row["status"]) for row in rows] == [
        ("web-01", None, "open"),
        ("web-02", "CVE-1", "open"),
        ("web-03", None, "missing"),
    ]


def test_items_add(mocked: responses.RequestsMock) -> None:
    mocked.post(
        f"{CASES_URL}/12/items",
        match=body({"inventory": 4, "items": [{"primary_key": "CVE-1"}, {"primary_key": "CVE-2"}]}),
        json={"added": 2},
    )

    result = run("cases", "items", "add", "OCM-12", "-", "--inventory", "vulnerabilities", stdin="CVE-1\nCVE-2\n")

    assert output(result) == {"case": "OCM-12", "added": 2}


@pytest.mark.parametrize(
    ("command", "resolved", "verb"), [("resolve", True, "Resolved"), ("reopen", False, "Reopened")]
)
def test_items_resolve_and_reopen(mocked: responses.RequestsMock, command: str, resolved: bool, verb: str) -> None:
    mocked.post(
        f"{CASES_URL}/12/items/resolve", match=body({"item_ids": [7], "is_resolved": resolved}), json={"updated": 1}
    )

    result = run("cases", "items", command, "OCM-12", "7", "-o", "table")

    assert f"{verb} 1 items of OCM-12" in result.stdout


def test_items_remove(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12/items", json=page(*ITEMS))
    mocked.post(f"{CASES_URL}/12/items/remove", match=body({"item_ids": [7, 9]}), json={"removed": 2})

    result = run("cases", "items", "remove", "OCM-12", "web-01", "9", "--yes")

    assert output(result) == {"case": "OCM-12", "removed": 2}


COMMENT = {
    "id": 3,
    "body": "<p>Rebooted.</p><p>Waiting.</p>",
    "author": ADMIN,
    "created_at": "2026-12-09T12:00:00Z",
    "replies": [{"id": 4, "body": "<p>ok</p>", "parent": 3, "author": None}],
}


def test_comments_list(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CASES_URL}/12/comments", json=page(COMMENT, count=3))

    table = run("cases", "comments", "list", "OCM-12", "-o", "table", "--limit", "1")
    rows = output(run("cases", "comments", "list", "OCM-12", "--limit", "1"))

    assert "Rebooted." in table.stdout
    assert "Showing 1 of 3 threads" in table.stderr
    assert [(row["id"], row["reply_to"], row["author"]) for row in rows] == [(3, None, "admin"), (4, 3, None)]
    assert rows[0]["body"] == COMMENT["body"]


def test_comments_add(mocked: responses.RequestsMock) -> None:
    mocked.post(
        f"{CASES_URL}/12/comments",
        match=body({"body": "<p>Done &amp; dusted</p>", "parent": 3}),
        status=201,
        json=COMMENT | {"id": 5},
    )

    result = run("cases", "comments", "add", "OCM-12", "Done & dusted", "--reply-to", "3", "-o", "table")

    assert "Commented on OCM-12: comment 5" in result.stdout


def test_comments_add_html_from_standard_input(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{CASES_URL}/12/comments", match=body({"body": "<p><b>x</b></p>"}), status=201, json=COMMENT)

    result = run("cases", "comments", "add", "12", "--body-file", "-", "--html", stdin="<p><b>x</b></p>\n")

    assert result.exit_code == 0, result.stderr


def test_comments_add_needs_text() -> None:
    result = run("cases", "comments", "add", "12", "--body-file", "-", stdin="   \n")

    assert result.exit_code == ExitCode.USAGE
    assert "give the comment as TEXT or with --body-file" in result.stderr


def test_comments_delete(mocked: responses.RequestsMock) -> None:
    mocked.delete(f"{CASES_URL}/12/comments/3", status=204)

    assert output(run("cases", "comments", "delete", "OCM-12", "3", "--yes")) == {"case": "OCM-12", "deleted": 3}


# -- Labels ---------------------------------------------------------------------------------------------------------


def test_labels(mocked: responses.RequestsMock) -> None:
    mocked.get(LABELS_URL, match=params({"search": "pr", "page": "1", "size": "20"}), json=page(LABEL))
    mocked.post(LABELS_URL, match=body({"name": "urgent", "color": "#EF4444"}), status=201, json=LABEL)
    mocked.get(LABELS_URL, match=params({"search": "prod", "page": "1", "size": "500"}), json=page(LABEL))
    mocked.get(f"{LABELS_URL}/2", json=LABEL)
    mocked.patch(f"{LABELS_URL}/2", match=body({"name": "live"}), json=LABEL | {"name": "live"})
    mocked.delete(f"{LABELS_URL}/2", status=204)

    assert output(run("cases", "labels", "list", "-s", "pr"))[0]["case_count"] == 3
    assert output(run("cases", "labels", "create", "urgent", "--color", "#EF4444"))["id"] == 2
    assert output(run("cases", "labels", "update", "prod", "--name", "live"))["name"] == "live"
    assert output(run("cases", "labels", "delete", "2", "--yes")) == {"deleted": 2, "name": "prod"}


def test_label_update_needs_a_change() -> None:
    result = run("cases", "labels", "update", "prod")

    assert result.exit_code == ExitCode.USAGE
    assert "give --name, --color or both" in result.stderr


# -- Teams ----------------------------------------------------------------------------------------------------------


def test_teams_list_and_get(mocked: responses.RequestsMock) -> None:
    child = TEAM | {"id": 5, "name": "Tier 2", "parent": 4, "lead": None, "members": None}
    mocked.get(TEAMS_URL, match=params({"page": "1", "size": "20"}), json=page(TEAM, child))
    mocked.get(f"{TEAMS_URL}/5", json=child)
    mocked.get(f"{TEAMS_URL}/4", json=TEAM)

    rows = output(run("cases", "teams", "list"))
    got = output(run("cases", "teams", "get", "5"))

    assert [(row["name"], row["parent"], row["lead"]) for row in rows] == [("SOC", None, "admin"), ("Tier 2", 4, None)]
    assert (got["parent"], got["members"]) == ("SOC", [])


def test_missing_team(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{TEAMS_URL}/9", status=404, json={"detail": "Not found."})
    mocked.get(TEAMS_URL, json=page())

    by_id = run("cases", "teams", "get", "9")
    by_name = run("cases", "teams", "get", "Nope")

    assert (by_id.exit_code, by_name.exit_code) == (ExitCode.NOT_FOUND, ExitCode.NOT_FOUND)
    assert "No team has the id 9" in by_id.stderr
    assert "No team has the name Nope" in by_name.stderr


def test_teams_create(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    me(mocked)
    mocked.get(f"{USERS_URL}/7", json={"id": 7, "username": "ali"})
    mocked.post(
        TEAMS_URL,
        match=body({"name": "Tier 2", "email": "t2@example.com", "parent": 4, "lead": 1, "members": [7]}),
        status=201,
        json=TEAM | {"id": 5, "name": "Tier 2"},
    )

    result = run(
        "cases", "teams", "create", "Tier 2", "--email", "t2@example.com", "--parent", "SOC", "--lead", "me",
        "--member", "7", "-o", "table",
    )  # fmt: skip

    assert "Created team Tier 2 (5)" in result.stdout


def test_teams_update(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.get(f"{USERS_URL}/1", json=ADMIN)
    mocked.get(f"{USERS_URL}/7", json={"id": 7, "username": "ali"})
    mocked.patch(
        f"{TEAMS_URL}/4",
        match=body({"name": "Blue", "members": [7], "parent": None, "lead": None}),
        json=TEAM | {"name": "Blue"},
    )

    result = run(
        "cases", "teams", "update", "SOC", "--name", "Blue", "--add-member", "7", "--remove-member", "1",
        "--parent", "none", "--lead", "none",
    )  # fmt: skip

    assert output(result)["name"] == "Blue"


def test_teams_update_removes_only_members(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.get(f"{USERS_URL}/7", json={"id": 7, "username": "ali"})

    result = run("cases", "teams", "update", "SOC", "--remove-member", "7")

    assert result.exit_code == ExitCode.USAGE
    assert "1 of the users to remove are not members of SOC" in result.stderr


def test_teams_update_keeps_the_members(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.patch(f"{TEAMS_URL}/4", match=body({"email": "soc@example.com"}), json=TEAM)

    assert run("cases", "teams", "update", "SOC", "--email", "soc@example.com").exit_code == 0


def test_teams_update_needs_a_change() -> None:
    result = run("cases", "teams", "update", "SOC")

    assert result.exit_code == ExitCode.USAGE


def test_teams_delete(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    mocked.delete(f"{TEAMS_URL}/4", status=204)

    assert output(run("cases", "teams", "delete", "SOC", "--yes")) == {"deleted": 4, "name": "SOC"}


# -- Rules ----------------------------------------------------------------------------------------------------------


RULE = {
    "id": 5,
    "name": "Critical",
    "enabled": True,
    "query": "q-1",
    "mode": "per_target",
    "title": "{query}: {count}",
    "priority": 4,
    "team": 4,
    "due_in_days": 7,
    "labels": [2],
    "last_run_result": {},
    "open_case_count": 2,
}


def test_rules_list_and_get(mocked: responses.RequestsMock) -> None:
    mocked.get(RULES_URL, match=params({"enabled": "false", "page": "1", "size": "20"}), json=page(RULE))
    mocked.get(f"{RULES_URL}/5", json=RULE)

    [listed] = output(run("cases", "rules", "list", "--disabled"))
    got = output(run("cases", "rules", "get", "5"))

    assert (listed["mode"], listed["priority"], listed["last_run_result"]) == ("per-target", "critical", None)
    assert got["query_id"] == "q-1"


def test_rules_create(mocked: responses.RequestsMock) -> None:
    team_lookup(mocked)
    me(mocked)
    mocked.get(f"{QUERIES_URL}/q-1", json={"id": "q-1", "name": "Critical", "type": 1})
    mocked.get(LABELS_URL, json=page(LABEL))
    expected = {
        "name": "Critical",
        "query": "q-1",
        "title": "{query}: {count}",
        "mode": "per_owner",
        "description": "<p>d</p>",
        "priority": 3,
        "assignee": 1,
        "team": 4,
        "due_in_days": 7,
        "labels": [2],
        "enabled": False,
    }
    mocked.post(RULES_URL, match=body(expected), status=201, json=RULE)

    result = run(
        "cases", "rules", "create", "Critical", "-q", "q-1", "-t", "{query}: {count}", "--mode", "per-owner",
        "--description", "d", "--priority", "high", "--assignee", "me", "--team", "SOC", "--due-in-days", "7",
        "--label", "prod", "--disabled", "-o", "table",
    )  # fmt: skip

    assert "Created rule Critical (5)" in result.stdout


def test_rules_create_with_defaults(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/q-1", json={"id": "q-1", "name": "Critical", "type": 1})
    expected = {"name": "R", "query": "q-1", "title": "T", "mode": "single", "enabled": True}
    mocked.post(RULES_URL, match=body(expected), status=201, json=RULE)

    assert run("cases", "rules", "create", "R", "-q", "q-1", "-t", "T").exit_code == 0


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["-q", "q-1"], "a rule needs the title of its cases"),
        (["-q", "q-1", "-t", "T", "--mode", "each"], "the modes are single, per-target and per-owner"),
        (["-q", "q-1", "-t", "T", "--due-in-days", "0"], "0 is not a number of days"),
    ],
)
def test_rules_create_usage_errors(request: pytest.FixtureRequest, arguments: list[str], message: str) -> None:
    if "-t" in arguments:
        server(request).get(f"{QUERIES_URL}/q-1", json={"id": "q-1", "name": "Critical", "type": 1})

    result = run("cases", "rules", "create", "R", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


def test_rules_update(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/q-2", json={"id": "q-2", "name": "Other", "type": 4})
    expected = {
        "name": "N",
        "query": "q-2",
        "mode": "single",
        "labels": [],
        "enabled": False,
        "assignee": None,
        "due_in_days": None,
    }
    mocked.patch(f"{RULES_URL}/5", match=body(expected), json=RULE)

    result = run(
        "cases", "rules", "update", "5", "--name", "N", "-q", "q-2", "--mode", "single", "--label", "",
        "--disable", "--assignee", "none", "--due-in-days", "none", "-o", "table",
    )  # fmt: skip

    assert "Updated rule Critical" in result.stdout


def test_rules_update_needs_a_change() -> None:
    assert run("cases", "rules", "update", "5").exit_code == ExitCode.USAGE


def test_rules_delete_and_run(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{RULES_URL}/5", json=RULE)
    mocked.delete(f"{RULES_URL}/5", status=204)
    mocked.post(f"{RULES_URL}/5/run", status=202, json={})

    assert output(run("cases", "rules", "delete", "5", "--yes")) == {"deleted": 5, "name": "Critical"}
    ran = run("cases", "rules", "run", "5")
    assert output(ran) == {"rule": 5, "queued": True}
    assert "octoxlabs cases rules get 5" in ran.stderr


def test_create_reports_a_description_file_that_is_not_there(tmp_path: Any) -> None:
    missing = tmp_path / "missing.txt"

    result = run("cases", "create", "-t", "T", "--description-file", str(missing))

    assert result.exit_code == ExitCode.ERROR
    assert f"{missing}: No such file or directory" in error_text(result)
    assert "Traceback" not in result.output + result.stderr
