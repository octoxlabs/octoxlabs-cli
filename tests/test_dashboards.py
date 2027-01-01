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


GROUPS_URL = f"{BASE_URL}/users/groups"


def body_of(call: Any) -> Any:
    return json.loads(call.request.body)


def with_group(mocked: responses.RequestsMock, group_id: int, name: str) -> None:
    mocked.get(
        GROUPS_URL, match=[matchers.query_param_matcher({"search": name}, strict_match=False)],
        json=page({"id": group_id, "name": name}),
    )  # fmt: skip


@pytest.mark.usefixtures("token_exchange")
def test_create_is_private_by_default(mocked: responses.RequestsMock) -> None:
    created = mocked.post(DASHBOARDS_URL, status=201, json=board(id=9, name="EDR", hr_groups=[]))

    result = run("dashboards", "create", "-n", "EDR")

    assert result.exit_code == 0, result.stderr
    assert body_of(created.calls[0]) == {"name": "EDR", "is_public": False}
    assert json.loads(result.stdout)["id"] == 9


@pytest.mark.usefixtures("token_exchange")
def test_create_a_public_dashboard(mocked: responses.RequestsMock) -> None:
    created = mocked.post(DASHBOARDS_URL, status=201, json=board(id=9, name="EDR", is_public=True))

    result = run("dashboards", "create", "-n", "EDR", "-d", "Agents", "--public", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert body_of(created.calls[0]) == {"name": "EDR", "description": "Agents", "is_public": True}
    assert result.stdout == "Created the dashboard EDR (id 9)\n"


@pytest.mark.usefixtures("token_exchange")
def test_create_shares_with_groups_by_name_or_id(mocked: responses.RequestsMock) -> None:
    with_group(mocked, 3, "SOC")
    mocked.get(f"{GROUPS_URL}/3", json={"id": 3, "name": "SOC"})
    created = mocked.post(DASHBOARDS_URL, status=201, json=board())

    result = run("dashboards", "create", "-n", "EDR", "--group", "SOC", "--group", "3")

    assert result.exit_code == 0, result.stderr
    assert body_of(created.calls[0]) == {"name": "EDR", "is_public": False, "groups": [3]}


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["create"], "a dashboard needs a name"),
        (["create", "-n", "EDR", "--public", "--group", "SOC"], "either --public or --group"),
        (["update", "2"], "give at least one of"),
        (["update", "2", "--name", ""], "a dashboard needs a name"),
    ],
)
def test_refused_options(args: list[str], message: str) -> None:
    result = run("dashboards", *args)

    assert result.exit_code == ExitCode.USAGE
    assert message in " ".join(result.stderr.replace("│", " ").split())


@pytest.mark.usefixtures("token_exchange")
def test_update_sends_only_what_is_given(mocked: responses.RequestsMock) -> None:
    updated = mocked.patch(f"{DASHBOARDS_URL}/2", json=board(name="Cloud"))

    result = run("dashboards", "update", "2", "--name", "Cloud", "--description", "", "--private", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert body_of(updated.calls[0]) == {"name": "Cloud", "description": "", "is_public": False}
    assert result.stdout == "Updated the dashboard Cloud\n"


@pytest.mark.usefixtures("token_exchange")
def test_update_adds_and_removes_groups_and_keeps_the_others(mocked: responses.RequestsMock) -> None:
    groups = [{"id": 3, "name": "SOC"}, {"id": 5, "name": "Interns"}, {"id": 6, "name": "IT"}]
    mocked.get(f"{DASHBOARDS_URL}/2", json=board(hr_groups=groups))
    with_group(mocked, 8, "Audit")
    updated = mocked.patch(f"{DASHBOARDS_URL}/2", json=board())

    result = run(
        "dashboards", "update", "2", "--add-group", "Audit", "--remove-group", "Interns", "--remove-group", "6"
    )

    assert result.exit_code == 0, result.stderr
    assert body_of(updated.calls[0]) == {"groups": [3, 8]}


@pytest.mark.usefixtures("token_exchange")
def test_update_removes_the_last_group(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DASHBOARDS_URL}/2", json=board())
    updated = mocked.patch(f"{DASHBOARDS_URL}/2", json=board(hr_groups=[]))

    result = run("dashboards", "update", "2", "--remove-group", "SOC")

    assert result.exit_code == 0, result.stderr
    assert body_of(updated.calls[0]) == {"groups": []}


@pytest.mark.usefixtures("token_exchange")
def test_update_refuses_to_remove_a_group_it_is_not_shared_with(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DASHBOARDS_URL}/2", json=board())

    result = run("dashboards", "update", "2", "--remove-group", "Interns")

    assert result.exit_code == ExitCode.USAGE
    assert "is not shared with the group Interns" in " ".join(result.stderr.replace("│", " ").split())


@pytest.mark.usefixtures("token_exchange")
def test_delete(mocked: responses.RequestsMock) -> None:
    for dashboard_id, name in ((2, "Organization"), (3, "Cloud")):
        mocked.get(f"{DASHBOARDS_URL}/{dashboard_id}", json=board(id=dashboard_id, name=name))
        mocked.delete(f"{DASHBOARDS_URL}/{dashboard_id}", status=204)

    result = run("dashboards", "delete", "2", "3", "2", "--yes")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"deleted": [2, 3]}


@pytest.mark.usefixtures("token_exchange")
def test_delete_needs_a_confirmation(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DASHBOARDS_URL}/2", json=board())

    result = run("dashboards", "delete", "2")

    assert result.exit_code == ExitCode.USAGE
    assert "Deleting dashboards needs a confirmation" in result.stderr


@pytest.mark.parametrize(
    ("changes", "described"),
    [
        ({}, "Organization (id 2, shared with SOC)"),
        ({"is_public": True, "is_constant": True}, "Organization (id 2, built in, public)"),
        ({"hr_groups": []}, "Organization (id 2)"),
    ],
)
@pytest.mark.usefixtures("token_exchange")
def test_delete_asks_and_says_who_else_sees_it(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any], described: str
) -> None:
    monkeypatch.setattr("octoxlabs_cli.prompts.can_prompt", lambda: True)
    mocked.get(f"{DASHBOARDS_URL}/2", json=board(**changes))

    result = run("dashboards", "delete", "2", stdin="n\n")

    assert result.exit_code == 1
    assert f"Delete the dashboard {described}, with its charts and widgets?" in result.stderr
