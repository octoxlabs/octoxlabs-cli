from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

import pytest
import responses
from responses import matchers

from octoxlabs_cli.errors import ExitCode
from octoxlabs_cli.listing import DEFAULT_LIMIT
from octoxlabs_cli.output import Progress
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

DISCOVERIES_URL = f"{BASE_URL}/discoveries/discoveries"


def discovery(discovery_id: int, status: int = 2, progress: float = 100, **extra: Any) -> dict[str, Any]:
    return {
        "id": discovery_id,
        "status": status,
        "progress": progress,
        "description": "Triggered connections.",
        "create_time": "2026-12-07T16:21:24+03:00",
        "start_time": "2026-12-07T16:21:24+03:00",
        "end_time": "2026-12-07T16:30:52+03:00" if status in (2, 3) else None,
        "is_adapterized": False,
        **extra,
    }


def page(ids: range, count: int) -> dict[str, Any]:
    return {"count": count, "results": [discovery(i) for i in ids]}


@pytest.fixture(autouse=True)
def no_sleep() -> Any:
    with mock.patch("octoxlabs._waiting.time.sleep") as sleep:
        yield sleep


@pytest.mark.usefixtures("token_exchange")
def test_list_shows_the_first_records_and_says_there_are_more(mocked: responses.RequestsMock) -> None:
    mocked.get(
        DISCOVERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": str(DEFAULT_LIMIT)})],
        json=page(range(100, 100 - DEFAULT_LIMIT, -1), 141),
    )

    result = run("discoveries", "list")

    assert result.exit_code == 0, result.stderr
    records = json.loads(result.stdout)
    assert len(records) == DEFAULT_LIMIT
    assert records[0] == {
        "id": 100,
        "status": "done",
        "progress": 100.0,
        "description": "Triggered connections.",
        "created_at": "2026-12-07T16:21:24+03:00",
        "started_at": "2026-12-07T16:21:24+03:00",
        "ended_at": "2026-12-07T16:30:52+03:00",
        "duration": "9m 28s",
        "duration_seconds": 568,
        "full_discovery": True,
    }
    assert (
        result.stderr == f"Showing {DEFAULT_LIMIT} of 141 discoveries. Use --page 2, --limit N or --all to see more.\n"
    )


@pytest.mark.usefixtures("token_exchange")
def test_list_with_a_limit_over_one_page(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("octoxlabs_cli.listing.PAGE_SIZE", 2)
    mocked.get(
        DISCOVERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "2"})],
        json=page(range(9, 7, -1), 9),
    )
    mocked.get(
        DISCOVERIES_URL,
        match=[matchers.query_param_matcher({"page": "2", "size": "2"})],
        json=page(range(7, 5, -1), 9),
    )

    result = run("discoveries", "list", "--limit", "3", "-o", "jsonl")

    assert result.exit_code == 0, result.stderr
    assert [json.loads(line)["id"] for line in result.stdout.splitlines()] == [9, 8, 7]
    assert "Showing 3 of 9" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_list_all_reads_every_page_and_says_nothing_more(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("octoxlabs_cli.listing.PAGE_SIZE", 2)
    mocked.get(
        DISCOVERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "2"})],
        json=page(range(3, 1, -1), 3),
    )
    mocked.get(
        DISCOVERIES_URL,
        match=[matchers.query_param_matcher({"page": "2", "size": "2"})],
        json=page(range(1, 0, -1), 3),
    )

    result = run("discoveries", "list", "--all", "-o", "jsonl")

    assert result.exit_code == 0, result.stderr
    assert [json.loads(line)["id"] for line in result.stdout.splitlines()] == [3, 2, 1]
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
def test_list_stops_at_an_empty_page(mocked: responses.RequestsMock) -> None:
    mocked.get(DISCOVERIES_URL, json={"count": 5, "results": []})
    result = run("discoveries", "list", "--all")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == []


@pytest.mark.usefixtures("token_exchange")
def test_list_filters_by_status(mocked: responses.RequestsMock) -> None:
    mocked.get(
        DISCOVERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "20", "status_in": "1,4,3"})],
        json={"count": 0, "results": []},
    )
    result = run("discoveries", "list", "--status", "running, pending", "--status", "ERROR", "-o", "table")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(("option", "value"), [("--full", "false"), ("--selected", "true")])
def test_list_filters_by_kind(mocked: responses.RequestsMock, option: str, value: str) -> None:
    mocked.get(
        DISCOVERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "20", "is_adapterized": value})],
        json={"count": 0, "results": []},
    )
    result = run("discoveries", "list", option)
    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--status", "bogus"), "unknown status bogus"),
        (("--limit", "2", "--all"), "use either --limit or --all"),
        (("--limit", "0"), "--limit"),
    ],
)
def test_list_usage_errors(args: tuple[str, ...], message: str) -> None:
    result = run("discoveries", "list", *args)
    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_get(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=3, progress=40))
    result = run("discoveries", "get", "7")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "error"


@pytest.mark.usefixtures("token_exchange")
def test_get_an_unknown_status(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=9))
    result = run("discoveries", "get", "7")
    assert json.loads(result.stdout)["status"] == "unknown_9"


@pytest.mark.usefixtures("token_exchange")
def test_last(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json=discovery(157, status=1, progress=37))
    result = run("discoveries", "last", "-o", "table")
    assert result.exit_code == 0, result.stderr
    assert "running" in result.stdout


@pytest.mark.usefixtures("token_exchange")
def test_last_when_none_has_started(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json={"status": 4})
    result = run("discoveries", "last")
    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No discovery has started yet" in result.stderr
    assert "octoxlabs discoveries start" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_start_every_connection(mocked: responses.RequestsMock) -> None:
    mocked.post(
        DISCOVERIES_URL,
        match=[matchers.json_params_matcher({})],
        json=discovery(158, status=1, progress=0),
        status=201,
    )

    result = run("discoveries", "start")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["id"] == 158
    assert "octoxlabs discoveries wait 158" in result.stderr


ADAPTERS_URL = f"{BASE_URL}/adapters/adapters"
CONNECTIONS_URL = f"{BASE_URL}/adapters/connections"


def adapter(adapter_id: int, slug: str, name: str) -> dict[str, Any]:
    return {"id": adapter_id, "slug": slug, "name": name, "status": 1}


def connections_of(mocked: responses.RequestsMock, adapter_id: int, *ids: int) -> None:
    mocked.get(
        CONNECTIONS_URL,
        match=[matchers.query_param_matcher({"adapter": str(adapter_id), "enabled": "true"}, strict_match=False)],
        json={"count": len(ids), "results": [{"id": i, "name": f"c{i}", "adapter": adapter_id} for i in ids]},
    )


@pytest.mark.usefixtures("token_exchange")
def test_start_the_enabled_connections_of_adapters(mocked: responses.RequestsMock) -> None:
    mocked.get(
        ADAPTERS_URL,
        json={
            "count": 2,
            "results": [
                adapter(54, "azure-entra", "Microsoft Azure Entra"),
                adapter(53, "azure", "Microsoft Azure Virtual Machines"),
            ],
        },
    )
    mocked.get(f"{ADAPTERS_URL}/153", json=adapter(153, "wmi", "WMI"))
    connections_of(mocked, 53, 7)
    connections_of(mocked, 153, 21, 22)
    mocked.post(
        DISCOVERIES_URL,
        match=[matchers.json_params_matcher({"adapterized_connections": [12, 7, 21, 22]})],
        json=discovery(158, status=4, progress=0, is_adapterized=True),
        status=201,
    )

    result = run("discoveries", "start", "-c", "12", "--adapter", "Azure,153")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["full_discovery"] is False
    assert result.stderr.splitlines()[:2] == [
        "azure (Microsoft Azure Virtual Machines): connection 7",
        "wmi (WMI): connection 21, 22",
    ]


@pytest.mark.usefixtures("token_exchange")
def test_a_connection_given_twice_is_fetched_once(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{ADAPTERS_URL}/153", json=adapter(153, "wmi", "WMI"))
    connections_of(mocked, 153, 21)
    mocked.post(
        DISCOVERIES_URL,
        match=[matchers.json_params_matcher({"adapterized_connections": [21]})],
        json=discovery(158, status=4, progress=0, is_adapterized=True),
        status=201,
    )

    result = run("discoveries", "start", "-c", "21", "--adapter", "153")

    assert result.exit_code == 0, result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_an_adapter_without_enabled_connections_starts_nothing(mocked: responses.RequestsMock) -> None:
    mocked.get(ADAPTERS_URL, json={"count": 1, "results": [adapter(153, "wmi", "WMI")]})
    connections_of(mocked, 153)

    result = run("discoveries", "start", "--adapter", "wmi")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "The adapter wmi (WMI) has no enabled connection" in result.stderr
    assert "octoxlabs connections list --adapter wmi" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_an_unknown_adapter_starts_nothing(mocked: responses.RequestsMock) -> None:
    mocked.get(ADAPTERS_URL, json={"count": 0, "results": []})

    result = run("discoveries", "start", "--adapter", "nope")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No adapter has the slug or name nope" in result.stderr
    assert "octoxlabs adapters list --search NAME" in result.stderr


def test_start_help_explains_full_and_selected_discoveries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("discoveries", "start", "--help")

    for text in (
        "--adapter aws-ec2 --adapter azure --adapter wmi",
        "a discovery is full",
        "Full discovery: no",
        "octoxlabs connections list --adapter aws-ec2",
    ):
        assert text in result.stdout


@pytest.mark.usefixtures("token_exchange")
def test_start_selected_connections_and_wait(mocked: responses.RequestsMock, no_sleep: mock.Mock) -> None:
    mocked.post(
        DISCOVERIES_URL,
        match=[matchers.json_params_matcher({"adapterized_connections": [12, 15]})],
        json=discovery(158, status=4, progress=0, is_adapterized=True),
        status=201,
    )
    mocked.get(f"{DISCOVERIES_URL}/158", json=discovery(158, status=1, progress=50, is_adapterized=True))
    mocked.get(f"{DISCOVERIES_URL}/158", json=discovery(158, status=2, is_adapterized=True))
    mocked.get(RUNS_URL, json={"count": 1, "results": [run_row(12)]})

    result = run("discoveries", "start", "-c", "12", "--connection", "15", "--wait", "--interval", "5")

    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    assert (data["id"], data["status"], data["full_discovery"]) == (158, "done", False)
    assert result.stderr == "Started discovery 158\n"
    no_sleep.assert_called_once_with(5)


@pytest.mark.usefixtures("token_exchange")
def test_wait_for_a_discovery_that_fails(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=3, progress=40))

    result = run("discoveries", "wait", "7")

    assert result.exit_code == ExitCode.JOB_FAILED
    assert json.loads(result.stdout)["status"] == "error"
    assert "Discovery 7 ended with the status error" in result.stderr
    assert "octoxlabs discoveries connections 7 --failing" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_wait_runs_out_of_time(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = iter(range(100))
    # The clock reads 0 when waiting starts, and 2 seconds later from then on.
    monkeypatch.setattr("octoxlabs._waiting.time.monotonic", lambda: 0.0 if next(calls) == 0 else 2.0)
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=1, progress=10))

    result = run("discoveries", "wait", "7", "--wait-timeout", "1")

    assert result.exit_code == ExitCode.WAIT_TIMEOUT
    assert result.stdout == ""
    assert "octoxlabs discoveries wait 7" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_wait_reports_progress(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=1, progress=37))
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7))
    with mock.patch.object(Progress, "update", autospec=True) as update:
        result = run("discoveries", "wait", "7")

    assert result.exit_code == 0, result.stderr
    assert [call.args[1] for call in update.call_args_list] == ["Discovery 7: running, 37%", "Discovery 7: done, 100%"]


@pytest.mark.parametrize("option", ["--interval", "--wait-timeout"])
@pytest.mark.parametrize("value", ["0", "-1", "nan"])
def test_wait_rejects_seconds_that_are_not_positive(option: str, value: str) -> None:
    result = run("discoveries", "wait", "7", option, value)
    assert result.exit_code == ExitCode.USAGE
    assert "seconds greater than" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_a_running_discovery_has_lasted_until_now(mocked: responses.RequestsMock) -> None:
    started = datetime.now(UTC) - timedelta(hours=1, minutes=2, seconds=3)
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=1, progress=40, start_time=started.isoformat()))

    result = run("discoveries", "get", "7")

    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["ended_at"] is None
    assert data["duration"].startswith("1h 2m ")
    assert 3723 <= data["duration_seconds"] < 3783


@pytest.mark.usefixtures("token_exchange")
def test_a_pending_discovery_has_no_duration(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DISCOVERIES_URL}/8", json=discovery(8, status=4, progress=0, start_time=None))

    result = run("discoveries", "get", "8")

    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    assert (data["duration"], data["duration_seconds"]) == (None, None)


@pytest.mark.usefixtures("token_exchange")
def test_the_table_shows_full_discovery_and_duration(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    mocked.get(DISCOVERIES_URL, json={"count": 2, "results": [discovery(2), discovery(1, is_adapterized=True)]})

    result = run("discoveries", "list", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "Full discovery" in result.stdout
    assert "Duration" in result.stdout
    assert "Selected connections" not in result.stdout
    lines = [line for line in result.stdout.splitlines() if "9m 28s" in line]
    assert len(lines) == 2
    assert lines[0].rstrip(" │").endswith("yes")
    assert lines[1].rstrip(" │").endswith("no")


@pytest.mark.usefixtures("token_exchange")
def test_start_connections_separated_by_commas(mocked: responses.RequestsMock) -> None:
    mocked.post(
        DISCOVERIES_URL,
        match=[matchers.json_params_matcher({"adapterized_connections": [12, 15, 16]})],
        json=discovery(158, status=4, progress=0, is_adapterized=True),
        status=201,
    )

    result = run("discoveries", "start", "-c", "12,15", "-c", " 16 ")

    assert result.exit_code == 0, result.stderr


def test_a_connection_id_that_is_not_a_number_is_a_usage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("discoveries", "start", "-c", "12,dc01")

    assert result.exit_code == ExitCode.USAGE
    assert "ids are whole numbers, not 'dc01'" in result.stderr


RUNS_URL = f"{BASE_URL}/discoveries/connections"


def run_row(connection_id: int, inventory: str = "device", status: int = 2, last_log: str | None = None,
            adapter: str = "aws-ec2", name: str = "ec2") -> dict[str, Any]:  # fmt: skip
    return {
        "id": connection_id * 10, "discovery_id": 164, "connection_id": connection_id, "connection_name": name,
        "adapter_slug": adapter, "inventory": inventory, "status": status, "last_log": last_log,
        "start_time": "2026-12-12T02:08:50+03:00", "end_time": "2026-12-12T02:09:40+03:00",
        "duration": "00:00:49.753000", "queue_duration": "00:00:07.695907",
    }  # fmt: skip


WMI_ERROR = "WMI inventory collect failed for 10.0.0.5: No route to host\nTraceback follows"
ROWS = [
    run_row(33, "device", last_log=WMI_ERROR, adapter="wmi", name="win-lab"),
    run_row(33, "user", last_log=WMI_ERROR, adapter="wmi", name="win-lab"),
    run_row(24, "ai", status=3, last_log="Status Code: 400", adapter="octo-ai-scanner", name="mcp"),
    run_row(10, "policy"),
]


@pytest.mark.usefixtures("token_exchange")
def test_connections_of_a_discovery(mocked: responses.RequestsMock) -> None:
    mocked.get(
        RUNS_URL,
        match=[matchers.query_param_matcher({"discovery_id": "164", "page": "1", "size": "500"})],
        json={"count": len(ROWS), "results": ROWS},
    )

    result = run("discoveries", "connections", "164")

    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    assert [(row["connection_id"], row["inventory"], row["status"], row["has_errors"]) for row in data] == [
        (33, "devices", "success", True),
        (33, "users", "success", True),
        (24, "ais", "error", True),
        (10, "policies", "success", False),
    ]
    assert data[0]["error"] == "WMI inventory collect failed for 10.0.0.5: No route to host"
    assert data[0]["last_log"] == WMI_ERROR
    assert (data[0]["duration"], data[0]["duration_seconds"], data[0]["queued"]) == ("49s", 49.753, "7s")
    assert result.stderr == (
        "2 connections left errors: win-lab (wmi), mcp (octo-ai-scanner). "
        "Only those: octoxlabs discoveries connections 164 --failing\n"
    )


@pytest.mark.usefixtures("token_exchange")
def test_failing_connections_of_the_last_discovery(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json=discovery(165))
    mocked.get(
        RUNS_URL,
        match=[matchers.query_param_matcher({"discovery_id": "165", "inventory": "device"}, strict_match=False)],
        json={"count": 2, "results": [ROWS[0], ROWS[3]]},
    )

    result = run("discoveries", "connections", "--failing", "-i", "devices")

    assert result.exit_code == 0, result.stderr
    assert [row["connection_id"] for row in json.loads(result.stdout)] == [33]
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
def test_no_failing_connections(mocked: responses.RequestsMock) -> None:
    mocked.get(RUNS_URL, json={"count": 1, "results": [ROWS[3]]})

    result = run("discoveries", "connections", "164", "--failing")

    assert json.loads(result.stdout) == []
    assert result.stderr == "No connection left errors in discovery 164.\n"


@pytest.mark.usefixtures("token_exchange")
def test_connections_table_shortens_long_errors(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "400")
    long_error = "x" * 150
    mocked.get(RUNS_URL, json={"count": 1, "results": [run_row(5, "unknown-kind", status=9, last_log=long_error)]})

    result = run("discoveries", "connections", "164", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "x" * 99 + "…" in result.stdout
    assert "x" * 100 not in result.stdout
    assert "unknown-kind" in result.stdout


@pytest.mark.usefixtures("token_exchange")
def test_connections_without_any_discovery(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json={})

    result = run("discoveries", "connections")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "Start one with: octoxlabs discoveries start" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_wait_warns_about_connections_that_left_errors(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DISCOVERIES_URL}/164", json=discovery(164))
    mocked.get(RUNS_URL, json={"count": 2, "results": [ROWS[0], ROWS[1]]})

    result = run("discoveries", "wait", "164")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == (
        "Warning: Discovery 164 is done, but 1 connection left errors: win-lab (wmi). "
        "See them with: octoxlabs discoveries connections 164 --failing\n"
    )


@pytest.mark.usefixtures("token_exchange")
def test_wait_says_nothing_more_when_connections_cannot_be_read(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DISCOVERIES_URL}/164", json=discovery(164))
    mocked.get(RUNS_URL, status=403, json={"detail": "You do not have permission to perform this action."})

    result = run("discoveries", "wait", "164")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""


# -- Steps and progress -----------------------------------------------------------------------------------------------

STEPS_URL = f"{BASE_URL}/discoveries/steps"


def step(step_id: int, name: str, status: int = 2, **extra: Any) -> dict[str, Any]:
    return {
        "id": step_id,
        "discovery_id": 7,
        "step": name,
        "status": status,
        "start_time": "2026-12-08T10:00:00+03:00",
        "end_time": "2026-12-08T10:01:05+03:00",
        "duration": "00:01:05",
        "queue_duration": "00:00:03",
        **extra,
    }


WAITING = {"start_time": None, "end_time": None, "duration": None, "queue_duration": None}
RUNNING = {"end_time": None, "duration": None}
STEPS = [
    step(24, "run_case_rules", 4, **WAITING),
    step(23, "fetch_product_cves", 1, **RUNNING),
    step(22, "aggregate_ais", 3),
    step(21, "refresh_indexes"),
]


def rows(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"count": len(items), "results": items}


@pytest.mark.usefixtures("configured", "token_exchange")
def test_steps_are_grouped_by_status(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json=discovery(7, status=1))
    mocked.get(STEPS_URL, json=rows(STEPS))

    result = run("discoveries", "steps")

    shown = json.loads(result.stdout)
    assert [(item["name"], item["status"]) for item in shown] == [
        ("Run Case Rules", "queued"),
        ("Fetch Product CVEs", "running"),
        ("Aggregate AIs", "error"),
        ("Refresh Indexes", "done"),
    ]
    assert shown[0]["duration"] is None
    assert shown[1]["duration_seconds"] > 0
    assert (shown[3]["step"], shown[3]["duration"], shown[3]["queued"]) == ("refresh_indexes", "1m 5s", "3s")
    assert "Discovery 7: 1 queued, 1 running, 1 error, 1 done" in result.stderr


@pytest.mark.usefixtures("configured", "token_exchange")
def test_steps_in_a_status(mocked: responses.RequestsMock) -> None:
    mocked.get(STEPS_URL, json=rows(STEPS))

    result = run("discoveries", "steps", "7", "--status", "error,queued")

    assert [item["status"] for item in json.loads(result.stdout)] == ["queued", "error"]


@pytest.mark.usefixtures("configured", "token_exchange")
def test_a_discovery_without_steps_yet(mocked: responses.RequestsMock) -> None:
    mocked.get(STEPS_URL, json=rows([]))

    result = run("discoveries", "steps", "7")

    assert json.loads(result.stdout) == []
    assert "has no operations yet" in result.stderr


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("steps", "7", "--status", "broken"), "unknown status broken; use queued, running, error, done"),
        (("progress", "7", "--wait-timeout", "5"), "--wait-timeout goes with --watch"),
    ],
)
def test_steps_and_progress_usage_errors(arguments: tuple[str, ...], message: str) -> None:
    result = run("discoveries", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in " ".join(result.stderr.replace("│", " ").split())


@pytest.mark.usefixtures("configured", "token_exchange")
def test_progress_shows_both_stages(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json=discovery(7, status=1, progress=85))
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=1, progress=85))
    mocked.get(RUNS_URL, json=rows([run_row(33)]))
    mocked.get(STEPS_URL, json=rows(STEPS))

    data = json.loads(run("discoveries", "progress").stdout)
    table = run("discoveries", "progress", "7", "-o", "table").stdout

    assert (data["discovery"]["status"], data["discovery"]["progress"]) == ("running", 85.0)
    assert [item["connection_id"] for item in data["connections"]] == [33]
    assert [item["step"] for item in data["steps"]][-1] == "refresh_indexes"
    assert "Discovery 7: running, 85%" in table
    assert table.index("Connections") < table.index("Operations") < table.index("Run Case Rules")


@pytest.mark.usefixtures("configured", "token_exchange")
@pytest.mark.parametrize(("ended", "code"), [(2, ExitCode.OK), (3, ExitCode.JOB_FAILED)])
def test_progress_follows_a_discovery_until_it_ends(
    mocked: responses.RequestsMock, no_sleep: mock.Mock, ended: int, code: ExitCode
) -> None:
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=1, progress=85))
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=ended))
    mocked.get(RUNS_URL, json=rows([run_row(33)]))
    mocked.get(STEPS_URL, json=rows(STEPS))
    seen: list[str] = []

    with mock.patch("octoxlabs_cli.output.Progress.update", lambda self, text: seen.append(text)):
        result = run("discoveries", "progress", "7", "--watch")

    assert result.exit_code == code, result.stderr
    assert json.loads(result.stdout)["discovery"]["id"] == 7
    [text] = seen
    assert text.splitlines() == [
        "Discovery 7: running, 85%",
        "Connections: 1 success",
        "Operations: 1 queued, 1 running, 1 error, 1 done",
        "  now: Fetch Product CVEs",
    ]


@pytest.mark.usefixtures("configured", "token_exchange")
def test_following_a_discovery_runs_out_of_time(
    mocked: responses.RequestsMock, no_sleep: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr("octoxlabs._waiting.time.monotonic", lambda: float(next(clock)))
    mocked.get(f"{DISCOVERIES_URL}/7", json=discovery(7, status=1))
    mocked.get(RUNS_URL, json=rows([]))
    mocked.get(STEPS_URL, json=rows([]))

    result = run("discoveries", "progress", "7", "--watch", "--wait-timeout", "15")

    assert result.exit_code == ExitCode.WAIT_TIMEOUT
    assert "octoxlabs discoveries wait 7" in result.stderr
