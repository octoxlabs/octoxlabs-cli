from __future__ import annotations

import json
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

DASHBOARDS_URL = f"{BASE_URL}/dashboards/dashboards"
CHARTS_URL = f"{BASE_URL}/dashboards/charts"
WIDGETS_URL = f"{BASE_URL}/widgets/widgets"
SNAPSHOTS_URL = f"{BASE_URL}/dashboards/discovery-data"

CHART = {
    "id": 2,
    "name": "Cloud coverage",
    "chart_type": "pie",
    "total_count": 68,
    "rows": [{"label": "Azure", "count": 17}, {"query_name": "AWS", "count": 51}],
}
WIDGET = {"id": 7, "title": None, "slug": "time-differential", "widget_data": {"result": {"azure": {"1-12-2026": 17}}}}


def page(*results: Any, count: int | None = None) -> dict[str, Any]:
    return {"count": len(results) if count is None else count, "results": list(results)}


def board(**changes: Any) -> dict[str, Any]:
    return {
        "id": 2,
        "name": "Organization",
        "description": "Cloud and users",
        "is_public": False,
        "is_constant": False,
        "hr_groups": [{"id": 3, "name": "SOC"}],
        "created_at": "2026-12-01T10:00:00+03:00",
        "updated_at": "2026-12-02T10:00:00+03:00",
        **changes,
    }


def with_items(mocked: responses.RequestsMock, charts: list[Any], widgets: list[Any]) -> None:
    mocked.get(f"{DASHBOARDS_URL}/2", json=board())
    mocked.get(
        CHARTS_URL,
        match=[matchers.query_param_matcher({"dashboard": "2", "page": "1", "size": "500"})],
        json=page(*charts),
    )
    mocked.get(
        WIDGETS_URL,
        match=[matchers.query_param_matcher({"dashboard": "2", "page": "1", "size": "500"})],
        json=page(*widgets),
    )


@pytest.mark.usefixtures("token_exchange")
def test_list(mocked: responses.RequestsMock) -> None:
    mocked.get(
        DASHBOARDS_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "20", "search": "org"})],
        json=page(board()),
    )

    result = run("dashboards", "list", "--search", "org")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {
            "id": 2,
            "name": "Organization",
            "description": "Cloud and users",
            "is_public": False,
            "is_built_in": False,
            "groups": ["SOC"],
            "created_at": "2026-12-01T10:00:00+03:00",
            "updated_at": "2026-12-02T10:00:00+03:00",
        }
    ]


@pytest.mark.usefixtures("token_exchange")
def test_list_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(DASHBOARDS_URL, json=page(board(is_constant=True)))

    result = run("dashboards", "list", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "Organization" in result.stdout
    assert "SOC" in result.stdout


@pytest.mark.usefixtures("token_exchange")
def test_get(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DASHBOARDS_URL}/2", json=board())

    result = run("dashboards", "get", "2")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["name"] == "Organization"


@pytest.mark.usefixtures("token_exchange")
def test_data_writes_charts_and_widgets_as_the_server_returns_them(mocked: responses.RequestsMock) -> None:
    with_items(mocked, [CHART], [WIDGET])

    result = run("dashboards", "data", "2")

    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["dashboard"]["name"] == "Organization"
    assert data["discovery_id"] is None
    assert data["charts"] == [CHART]
    assert data["widgets"] == [WIDGET]


@pytest.mark.usefixtures("token_exchange")
def test_data_of_a_discovery(mocked: responses.RequestsMock) -> None:
    with_items(mocked, [CHART], [])
    mocked.post(
        SNAPSHOTS_URL,
        match=[matchers.json_params_matcher({"discovery_id": 150, "dashboard_id": 2})],
        json={"discovery": 150, "charts": [{"id": 2, "total_count": 60}], "widgets": []},
    )

    result = run("dashboards", "data", "2", "--discovery", "150", "-o", "jsonl")

    assert result.exit_code == 0, result.stderr
    assert result.stdout.count("\n") == 1
    data = json.loads(result.stdout)
    assert data["discovery_id"] == 150
    assert data["charts"] == [{**CHART, "total_count": 60}]


@pytest.mark.usefixtures("token_exchange")
def test_data_as_a_table_has_a_line_per_chart_and_widget(mocked: responses.RequestsMock) -> None:
    with_items(mocked, [CHART, {"id": 3, "name": "Odd", "rows": None}], [WIDGET])

    result = run("dashboards", "data", "2", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "Azure: 17" in result.stdout
    assert "AWS:" in result.stdout
    assert "time-differential" in result.stdout
    assert "octoxlabs dashboards data 2 -o json" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_data_of_an_empty_dashboard_as_a_table(mocked: responses.RequestsMock) -> None:
    with_items(mocked, [], [])

    result = run("dashboards", "data", "2", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "has no charts or widgets" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_data_of_a_dashboard_you_cannot_see(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DASHBOARDS_URL}/9", status=404, json={"detail": "No Dashboard matches the given query."})

    result = run("dashboards", "data", "9")

    assert result.exit_code == ExitCode.NOT_FOUND
