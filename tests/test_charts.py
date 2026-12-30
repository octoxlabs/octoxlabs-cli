"""``octoxlabs dashboards charts`` and ``widgets``."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

CHARTS_URL = f"{BASE_URL}/dashboards/charts"
WIDGETS_URL = f"{BASE_URL}/widgets/widgets"
QUERIES_URL = f"{BASE_URL}/queries/queries"

CHART: dict[str, Any] = {
    "id": 5,
    "dashboard": 2,
    "dashboard_name": "Main",
    "name": "Coverage",
    "chart_type": "bar",
    "inventory_type": None,
    "group_by_field": None,
    "group_by_type": 1,
    "total_count": 6,
    "rows": [
        {"id": 11, "label": "EDR", "query": "q-1", "color": "#3398DB", "count": 4},
        {"id": 12, "label": "AV", "query": "q-2", "color": "#222", "count": 2},
    ],
}
GROUP_CHART: dict[str, Any] = {
    **CHART,
    "group_by_field": "OS.Type",
    "group_by_query": "q-9",
    "group_by_query_name": "Cloud",
    "group_by_data": [{"key": "Linux", "doc_count": 43}],
    "rows": [],
}
WIDGET: dict[str, Any] = {
    "id": 7,
    "dashboard": 2,
    "dashboard_name": "Main",
    "slug": "query-trend",
    "title": None,
    "options": {"target": 90, "benchmark_query": "q-1"},
    "widget_data": {"result": 1},
}
KEPT = [
    {"id": 11, "query": "q-1", "label": "EDR", "color": "#3398DB"},
    {"id": 12, "query": "q-2", "label": "AV", "color": "#222"},
]


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


def body(expected: dict[str, Any]) -> list[Any]:
    return [matchers.json_params_matcher(expected, strict_match=True)]


def output(result: Any) -> Any:
    assert result.exit_code == 0, result.output + result.stderr
    return json.loads(result.stdout)


def error_text(result: Any) -> str:
    return " ".join(re.sub(r"[│╭╮╰╯─]", " ", result.stderr).split())


def saved_query(query_id: str, name: str) -> dict[str, Any]:
    return {"id": query_id, "name": name, "text": "a = b", "type": 1}


# -- Charts -----------------------------------------------------------------------------------------------------------


def test_get_a_chart(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{CHARTS_URL}/5", json=CHART)
    mocked.get(f"{CHARTS_URL}/6", json=GROUP_CHART)

    assert output(run("dashboards", "charts", "get", "5")) == CHART
    table = run("dashboards", "charts", "get", "6", "-o", "table").stdout
    assert "Linux: 43" in table
    assert "2 (Main)" in table


def test_create_a_chart_of_queries(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/q-2", json=saved_query("q-2", "Antivirus"))
    expected = {
        "dashboard": 2,
        "name": "Coverage",
        "chart_type": "bar",
        "labels": [
            {"query": "q-1", "label": "EDR = on", "color": "#3398DB"},
            {"query": "q-2", "label": "Antivirus", "color": "#2ECC70"},
        ],
        "legend_position": "left",
    }
    mocked.post(CHARTS_URL, match=body(expected), status=201, json=CHART)

    result = run(
        "dashboards", "charts", "create", "2", "-n", "Coverage", "--type", "bar", "--row", "q-1=EDR = on",
        "--row", "q-2", "--legend-position", "left", "-o", "table",
    )  # fmt: skip

    assert "11 EDR: 4" in result.stdout, result.stderr


def test_create_a_chart_of_a_field(mocked: responses.RequestsMock) -> None:
    expected = {
        "dashboard": 2,
        "name": "By vendor",
        "chart_type": "pie",
        "group_by_field": "Vendor",
        "group_by_query": None,
        "group_by_type": 15,
        "colors": ["#111", "#222"],
        "width": 6,
    }
    mocked.post(CHARTS_URL, match=body(expected), status=201, json=GROUP_CHART)

    result = run(
        "dashboards", "charts", "create", "2", "-n", "By vendor", "--type", "PIE", "--group-by", "Vendor",
        "-i", "products", "--color", "#111", "--color", "#222", "--width", "6",
    )  # fmt: skip

    assert output(result)["id"] == 5


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "give either --row or --group-by"),
        (["--row", "q", "--group-by", "F"], "give either --row or --group-by"),
        (["--row", "q=l", "-i", "users"], "--query-id and --inventory go with --group-by"),
        (["--row", "=EDR"], "'=EDR' is not QUERY_ID or QUERY_ID=LABEL"),
        (["--group-by", "F", "--width", "13"], "less than or equal to 12"),
    ],
)
def test_create_chart_usage_errors(arguments: list[str], message: str) -> None:
    result = run("dashboards", "charts", "create", "2", "-n", "N", "--type", "bar", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


@pytest.mark.parametrize(
    ("current", "arguments", "sent"),
    [
        (CHART, ["--name", "New", "--type", "pie"], {"name": "New", "chart_type": "pie", "labels": KEPT}),
        # The new row takes the first colour the others leave free.
        (
            CHART,
            ["--add-row", "q-3=New"],
            {"labels": [*KEPT, {"query": "q-3", "label": "New", "color": "#2ECC70"}]},
        ),
        (CHART, ["--remove-row", "11"], {"labels": KEPT[1:]}),
        (CHART, ["--row", "q-3=New"], {"labels": [{"query": "q-3", "label": "New", "color": "#3398DB"}]}),
        (
            GROUP_CHART,
            ["--no-query", "--color", "#111"],
            {"group_by_field": "OS.Type", "group_by_query": None, "group_by_type": 1, "colors": ["#111"]},
        ),
        (
            GROUP_CHART,
            ["-q", "q-1", "-i", "devices"],
            {"group_by_field": "OS.Type", "group_by_query": "q-1", "group_by_type": 1},
        ),
    ],
)
def test_update_a_chart(
    mocked: responses.RequestsMock, current: dict[str, Any], arguments: list[str], sent: dict[str, Any]
) -> None:
    mocked.get(f"{CHARTS_URL}/5", json=current)
    expected = {"dashboard": 2, "name": "Coverage", "chart_type": "bar", **sent}
    mocked.put(f"{CHARTS_URL}/5", match=body(expected), json=CHART)

    assert output(run("dashboards", "charts", "update", "5", *arguments))["id"] == 5


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "give at least one thing to change"),
        (["--row", "q", "--add-row", "r"], "--row replaces every row"),
        (["-q", "q", "--no-query"], "give --query-id or --no-query, not both"),
    ],
)
def test_update_chart_usage_errors(arguments: list[str], message: str) -> None:
    result = run("dashboards", "charts", "update", "5", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


@pytest.mark.parametrize(
    ("current", "arguments", "message"),
    [
        (CHART, ["--remove-row", "99"], "chart 5 has no row 99"),
        (CHART, ["--remove-row", "11", "--remove-row", "12"], "a chart needs at least one row"),
        (GROUP_CHART, ["--add-row", "q-3=N"], "chart 5 shows the field OS.Type; give it rows with --row"),
        ({**CHART, "inventory_type": 1}, ["--name", "N"], "is on an inventory's page"),
    ],
)
def test_changes_a_chart_cannot_take(
    mocked: responses.RequestsMock, current: dict[str, Any], arguments: list[str], message: str
) -> None:
    mocked.get(f"{CHARTS_URL}/5", json=current)

    result = run("dashboards", "charts", "update", "5", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


def test_delete_charts(mocked: responses.RequestsMock) -> None:
    for chart_id in (5, 6):
        mocked.get(f"{CHARTS_URL}/{chart_id}", json={**CHART, "id": chart_id})
        mocked.delete(f"{CHARTS_URL}/{chart_id}", status=204)

    assert output(run("dashboards", "charts", "delete", "5", "6", "5", "--yes")) == {"deleted": [5, 6]}


# -- Widgets ----------------------------------------------------------------------------------------------------------


def widget_type(mocked: responses.RequestsMock) -> None:
    kinds = {
        "benchmark_query": "query",
        "target": "float",
        "is_reverse": "bool",
        "queries": "list",
        "note": "text",
    }
    options = [{"name": name, "label": name, "type": kind, "required": False} for name, kind in kinds.items()]
    mocked.get(f"{BASE_URL}/widgets/detail/query-trend", json={"slug": "query-trend", "options": options})


def test_widget_options(mocked: responses.RequestsMock) -> None:
    widget_type(mocked)

    first, *_ = output(run("dashboards", "widgets", "options", "query-trend"))

    assert (first["name"], first["type"], first["required"], first["choices"]) == (
        "benchmark_query",
        "query",
        False,
        None,
    )


def test_get_a_widget(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{WIDGETS_URL}/7", json=WIDGET)

    assert output(run("dashboards", "widgets", "get", "7")) == WIDGET
    assert '"target": 90' in run("dashboards", "widgets", "get", "7", "-o", "table").stdout


def test_options_are_read_as_the_types_the_widget_takes(mocked: responses.RequestsMock) -> None:
    widget_type(mocked)
    expected = {
        "dashboard": 2,
        "slug": "query-trend",
        "title": "T",
        "options": {"benchmark_query": "123", "target": 9.5, "is_reverse": True, "queries": ["a", "b"], "note": "a=b"},
        "width": 3,
        "height": 12,
    }
    mocked.post(WIDGETS_URL, match=body(expected), status=201, json=WIDGET)

    result = run(
        "dashboards", "widgets", "create", "2", "query-trend", "-t", "T", "--option", "benchmark_query=123",
        "--option", "target=9.5", "--option", "is_reverse=true", "--option", "queries=a,b", "--option", "note=a=b",
    )  # fmt: skip

    assert output(result)["id"] == 7


def test_the_server_judges_a_value_of_the_wrong_type(mocked: responses.RequestsMock) -> None:
    widget_type(mocked)
    sent = matchers.json_params_matcher({"options": {"target": "high"}}, strict_match=False)
    mocked.post(WIDGETS_URL, match=[sent], status=400, json={"target": ["A valid number is required."]})

    result = run("dashboards", "widgets", "create", "2", "query-trend", "--option", "target=high")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "A valid number is required." in result.stderr


def test_options_from_a_file(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    file = tmp_path / "options.json"
    file.write_text('{"target": 1, "groups": [{"queries": []}]}', encoding="utf-8")
    widget_type(mocked)
    options = {"target": 95, "groups": [{"queries": []}]}
    expected = {"dashboard": 2, "slug": "query-trend", "options": options, "width": 4, "height": 6}
    mocked.post(WIDGETS_URL, match=body(expected), status=201, json=WIDGET)
    mocked.patch(f"{WIDGETS_URL}/7", match=body({"options": {"target": 2}}), json=WIDGET)

    output(
        run(
            "dashboards", "widgets", "create", "2", "query-trend", "--options-file", str(file),
            "--option", "target=95", "--width", "4", "--height", "6",
        )
    )  # fmt: skip
    output(run("dashboards", "widgets", "update", "7", "--options-file", "-", stdin='{"target": 2}'))


def test_update_changes_one_option_and_keeps_the_others(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{WIDGETS_URL}/7", json=WIDGET)
    widget_type(mocked)
    expected = {"title": "T", "options": {"benchmark_query": "q-1", "target": 95}}
    mocked.patch(f"{WIDGETS_URL}/7", match=body(expected), json=WIDGET)

    output(run("dashboards", "widgets", "update", "7", "--title", "T", "--option", "target=95"))


@pytest.mark.parametrize(
    ("option", "message"),
    [
        ("target", "'target' is not NAME=VALUE"),
        ("nope=1", "query-trend has no option nope; it takes benchmark_query, target"),
        ("=1", "'=1' is not NAME=VALUE"),
    ],
)
def test_wrong_options(mocked: responses.RequestsMock, option: str, message: str) -> None:
    widget_type(mocked)

    result = run("dashboards", "widgets", "create", "2", "query-trend", "--option", option)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


@pytest.mark.parametrize(("text", "message"), [("{", "the file is not JSON"), ("[]", "does not hold a JSON object")])
def test_wrong_options_files(text: str, message: str) -> None:
    result = run("dashboards", "widgets", "create", "2", "text", "--options-file", "-", stdin=text)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


def test_update_a_widget_needs_a_change() -> None:
    result = run("dashboards", "widgets", "update", "7")

    assert result.exit_code == ExitCode.USAGE
    assert "give at least one thing to change" in error_text(result)


def test_delete_a_widget_asks_first(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{WIDGETS_URL}/7", json=WIDGET)
    mocked.delete(f"{WIDGETS_URL}/7", status=204)

    result = run("dashboards", "widgets", "delete", "7", "-o", "table", stdin="y\n")

    assert result.exit_code == 0, result.stderr
    assert "Delete the widget 7 (query-trend)?" in result.output
    assert "Deleted 7" in result.stdout
