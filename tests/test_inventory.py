from __future__ import annotations

import json
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli.commands import inventory
from octoxlabs_cli.commands.inventory import flatten, has_field
from octoxlabs_cli.errors import ExitCode
from octoxlabs_cli.listing import DEFAULT_LIMIT
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

DEVICES_URL = f"{BASE_URL}/devices/devices"
FIELD_MAP_URL = f"{BASE_URL}/configurations/discovery"


def device(number: int, **extra: Any) -> dict[str, Any]:
    return {
        "Hostname": f"web-{number:02}",
        "Adapters": ["aws-ec2", "crowdstrike"],
        "Domain": None,
        "OS": {"Type": "Linux", "Version": {"Major": 22}},
        **extra,
    }


def search_body(**changes: Any) -> dict[str, Any]:
    return {"query": "", "fields": None, "ordering": [], "index_id": None, "page": 1, "size": DEFAULT_LIMIT, **changes}


def scroll_body(**changes: Any) -> dict[str, Any]:
    return {"query": "", "fields": None, "ordering": [], "index_id": None, "size": 500, "scrollable": True, **changes}


@pytest.mark.usefixtures("token_exchange")
def test_search_writes_the_records_as_the_server_sent_them(mocked: responses.RequestsMock) -> None:
    records = [device(number) for number in range(1, DEFAULT_LIMIT + 1)]
    mocked.post(
        DEVICES_URL, match=[matchers.json_params_matcher(search_body())], json={"count": 30, "results": records}
    )

    result = run("devices", "search")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == records
    assert result.stderr == f"Showing {DEFAULT_LIMIT} of 30 devices. Use --page 2, --limit N or --all to see more.\n"


@pytest.mark.usefixtures("token_exchange")
def test_search_sends_the_query_fields_order_and_discovery(mocked: responses.RequestsMock) -> None:
    expected = search_body(
        query="OS.Type = Linux",
        fields=["Hostname", "OS.Type", "Adapters"],
        ordering=[{"field": "LastSeen", "order": "desc"}, {"field": "Hostname", "order": "asc"}],
        index_id=158,
        size=5,
    )
    mocked.post(DEVICES_URL, match=[matchers.json_params_matcher(expected)], json={"count": 1, "results": [device(1)]})

    result = run(
        "devices",
        "search",
        "OS.Type = Linux",
        "-f",
        " Hostname, OS.Type ,,",
        "--field",
        "Adapters",
        "--sort",
        "-LastSeen",
        "--sort",
        "Hostname",
        "--discovery",
        "158",
        "--limit",
        "5",
    )

    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
def test_a_table_flattens_nested_fields(mocked: responses.RequestsMock) -> None:
    mocked.post(DEVICES_URL, json={"count": 2, "results": [device(1), device(2, Owner="ops")]})

    result = run("devices", "search", "-o", "table")

    assert result.exit_code == 0, result.stderr
    header = result.stdout.splitlines()[1]
    assert [cell.strip() for cell in header.strip("┃").split("┃")] == [
        "Hostname",
        "Adapters",
        "Domain",
        "OS.Type",
        "OS.Version.Major",
        "Owner",
    ]
    assert "aws-ec2," in result.stdout
    assert "crowdstrike" in result.stdout


@pytest.mark.usefixtures("token_exchange")
def test_a_table_follows_the_order_of_the_requested_fields(mocked: responses.RequestsMock) -> None:
    record = device(1)
    mocked.post(DEVICES_URL, json={"count": 1, "results": [{"Hostname": record["Hostname"], "OS": record["OS"]}]})

    result = run("devices", "search", "-f", "OS,Hostname", "-o", "table")

    header = result.stdout.splitlines()[1]
    assert [cell.strip() for cell in header.strip("┃").split("┃")] == ["OS.Type", "OS.Version.Major", "Hostname"]


@pytest.mark.usefixtures("token_exchange")
def test_a_table_of_no_records(mocked: responses.RequestsMock) -> None:
    mocked.post(DEVICES_URL, json={"count": 0, "results": []})

    result = run("devices", "search", "-f", "Hostname", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "Hostname" in result.stdout
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
def test_a_field_no_record_has_is_named(mocked: responses.RequestsMock) -> None:
    mocked.post(DEVICES_URL, json={"count": 1, "results": [device(1)]})

    result = run("devices", "search", "-f", "Hostname,OS.Version.Major,Nope")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == ("Warning: No record has the field Nope. List the fields with: octoxlabs devices fields\n")


@pytest.mark.usefixtures("token_exchange")
def test_all_scrolls_through_every_record(mocked: responses.RequestsMock) -> None:
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher(scroll_body())],
        json={"count": 3, "scroll_id": "s1", "results": [device(1), device(2)]},
    )
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher(scroll_body(scroll_id="s1"))],
        json={"count": 3, "scroll_id": "s1", "results": [device(3)]},
    )
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher(scroll_body(scroll_id="s1"))],
        json={"count": 3, "scroll_id": "s1", "results": []},
    )

    result = run("devices", "search", "--all", "-o", "jsonl")

    assert result.exit_code == 0, result.stderr
    assert [json.loads(line)["Hostname"] for line in result.stdout.splitlines()] == ["web-01", "web-02", "web-03"]
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
def test_a_limit_beyond_paging_scrolls_and_counts(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inventory, "MAX_PAGED_RESULTS", 2)
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher(scroll_body())],
        json={"count": 5, "scroll_id": "s1", "results": [device(1), device(2), device(3), device(4)]},
    )
    mocked.post(
        DEVICES_URL,
        match=[
            matchers.json_params_matcher({"query": "", "fields": None, "ordering": [], "index_id": None, "size": 0})
        ],
        json={"count": 5, "results": []},
    )

    result = run("devices", "search", "--limit", "3", "-o", "jsonl")

    assert result.exit_code == 0, result.stderr
    assert len(result.stdout.splitlines()) == 3
    assert result.stderr == "Showing 3 of 5 devices. Use --page 2, --limit N or --all to see more.\n"


@pytest.mark.usefixtures("token_exchange")
def test_a_page_of_records(mocked: responses.RequestsMock) -> None:
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher(search_body(page=3, size=10))],
        json={"count": 78, "results": [device(number) for number in range(21, 31)]},
    )

    result = run("devices", "search", "--page", "3", "--limit", "10")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)[0]["Hostname"] == "web-21"
    assert result.stderr == "Showing 21-30 of 78 devices. Use --page 4 to see more.\n"


@pytest.mark.parametrize(("page", "limit"), [("21", "500"), ("501", "20")])
def test_pages_stop_at_ten_thousand_records(page: str, limit: str) -> None:
    result = run("devices", "search", "--page", page, "--limit", limit)
    assert result.exit_code == ExitCode.USAGE
    assert "pages reach only the first 10,000 records" in " ".join(result.stderr.split())


@pytest.mark.usefixtures("token_exchange")
def test_the_last_page_within_ten_thousand_records(mocked: responses.RequestsMock) -> None:
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher(search_body(page=20, size=500))],
        json={"count": 12_000, "results": [device(1)] * 500},
    )
    result = run("devices", "search", "--page", "20", "--limit", "500")
    assert result.exit_code == 0, result.stderr


def test_limit_and_all_together_are_a_usage_error() -> None:
    result = run("devices", "search", "--limit", "5", "--all")
    assert result.exit_code == ExitCode.USAGE


@pytest.mark.usefixtures("token_exchange")
def test_count(mocked: responses.RequestsMock) -> None:
    mocked.post(
        DEVICES_URL,
        match=[
            matchers.json_params_matcher(
                {"query": "OS.Type = Linux", "fields": None, "ordering": [], "index_id": None, "size": 0}
            )
        ],
        json={"count": 46, "results": []},
    )

    result = run("devices", "count", "OS.Type = Linux")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 46}


@pytest.mark.usefixtures("token_exchange")
def test_count_as_a_sentence(mocked: responses.RequestsMock) -> None:
    mocked.post(DEVICES_URL, json={"count": 46, "results": []})
    result = run("devices", "count", "-o", "table")
    assert result.stdout == "46 devices\n"


@pytest.mark.usefixtures("token_exchange")
def test_get_writes_the_record_as_the_server_sent_it(mocked: responses.RequestsMock) -> None:
    mocked.post(
        f"{DEVICES_URL}/web-01",
        match=[matchers.json_params_matcher({"fields": ["Hostname", "OS"], "index_id": 158})],
        json=device(1),
    )

    result = run("devices", "get", "web-01", "-f", "Hostname,OS", "--discovery", "158")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == device(1)


@pytest.mark.usefixtures("token_exchange")
def test_get_as_a_table_flattens_the_record(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{DEVICES_URL}/web-01", match=[matchers.json_params_matcher({})], json=device(1))

    result = run("devices", "get", "web-01", "-o", "table")

    assert result.exit_code == 0, result.stderr
    rows = dict(line.split(maxsplit=1) for line in result.stdout.splitlines() if len(line.split()) > 1)
    assert rows["OS.Version.Major"].strip() == "22"
    assert rows["Adapters"].strip() == "aws-ec2, crowdstrike"


@pytest.mark.usefixtures("token_exchange")
def test_get_an_unknown_record(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{DEVICES_URL}/nope", status=404, json={"detail": "Not found."})

    result = run("devices", "get", "nope")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert result.stdout == ""


@pytest.mark.usefixtures("token_exchange")
def test_fields_are_sorted_by_name(mocked: responses.RequestsMock) -> None:
    mocked.get(
        FIELD_MAP_URL,
        json={
            "field_map": {
                "Hostname": {"value_type": "text", "has_keyword": True},
                "adapterCount": {"value_type": "long", "has_keyword": False},
                "OS.Type": {"value_type": "text", "has_keyword": True},
            },
            "user_field_map": {"Username": {"value_type": "text", "has_keyword": True}},
        },
    )

    result = run("devices", "fields")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {"name": "adapterCount", "type": "long", "has_keyword": False},
        {"name": "Hostname", "type": "text", "has_keyword": True},
        {"name": "OS.Type", "type": "text", "has_keyword": True},
    ]


def test_flatten() -> None:
    assert flatten({"a": 1, "b": {"c": {"d": 2}, "e": []}, "f": {}}) == {"a": 1, "b.c.d": 2, "b.e": [], "f": {}}


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("Hostname", True),
        ("Domain", True),
        ("OS", True),
        ("OS.Type", True),
        ("OS.Version.Major", True),
        ("OS.Nope", False),
        ("Hostname.Nope", False),
        ("Nope", False),
    ],
)
def test_has_field(field: str, expected: bool) -> None:
    assert has_field(device(1), field) is expected


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    "args",
    [
        ("devices", "search", "--discovery", "159"),
        ("devices", "count", "--discovery", "159"),
        ("devices", "get", "web-01", "--discovery", "159"),
    ],
)
def test_a_discovery_without_an_inventory(mocked: responses.RequestsMock, args: tuple[str, ...]) -> None:
    mocked.post(DEVICES_URL, status=404, json={"detail": "No Discovery matches the given query."})
    mocked.post(f"{DEVICES_URL}/web-01", status=404, json={"detail": "No Discovery matches the given query."})
    mocked.assert_all_requests_are_fired = False

    result = run(*args)

    assert result.exit_code == ExitCode.NOT_FOUND
    assert result.stdout == ""
    assert result.stderr.startswith(
        "Error: No Discovery matches the given query.\nHint: Only a discovery that is done"
    )
    assert "discovery 159 may not be one" in " ".join(result.stderr.split())


@pytest.mark.parametrize(("inventory", "note"), [("devices", False), ("vulnerabilities", True)])
def test_search_help_explains_the_query_syntax(inventory: str, note: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run(inventory, "search", "--help")

    assert result.exit_code == 0
    for text in (
        "Query syntax",
        "FIELD ~ text",
        "IN [[a, b]]",
        "is EMPTY",
        "RE //regex//",
        "OR binds loosest",
        "Nested queries",
        "{WindowsFeatures[Name ~ ASP.NET;; Version < 4.8.4813.0]}",
    ):
        assert text in result.stdout
    assert f"octoxlabs {inventory} fields" in result.stdout
    assert f"octoxlabs queries list --inventory {inventory}" in result.stdout
    assert ("the examples use device fields" in result.stdout) is note


def test_count_help_points_to_the_query_syntax(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("users", "count", "--help")

    assert result.exit_code == 0
    assert "The query syntax: octoxlabs help query-syntax" in result.stdout


def test_an_inventory_points_to_the_query_syntax(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("vulnerabilities", "--help")

    assert "The query language: octoxlabs help query-syntax" in result.stdout
    assert "The field names: octoxlabs vulnerabilities fields" in result.stdout


NO_MATCH = (
    "No devices match the query. A misspelled field, or a value in the wrong case, matches nothing rather than "
    "failing: see octoxlabs help query-syntax, and the field names with: octoxlabs devices fields\n"
)


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize("command", ["search", "count"])
def test_a_query_that_finds_nothing_says_where_to_look(mocked: responses.RequestsMock, command: str) -> None:
    mocked.post(DEVICES_URL, json={"count": 0, "results": []})

    result = run("devices", command, "OS.Type = windows")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) in ([], {"count": 0})
    assert result.stderr == NO_MATCH


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize("args", [["search"], ["count"], ["search", "OS.Type = Windows", "--page", "3"]])
def test_no_hint_without_a_query_or_past_the_first_page(mocked: responses.RequestsMock, args: list[str]) -> None:
    mocked.post(DEVICES_URL, json={"count": 0, "results": []})

    result = run("devices", *args)

    assert result.exit_code == 0, result.stderr
    assert "No devices match" not in result.stderr


DEVICE_FIELDS = {
    "field_map": {
        "Hostname": {"value_type": "text", "has_keyword": True},
        "OS.Type": {"value_type": "text", "has_keyword": True},
        "Category": {"value_type": "text", "has_keyword": True},
    }
}


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("query", "hint"),
    [
        (
            "hostname = web-01 AND Foo = 1",
            "No devices match: the inventory has no fields hostname (did you mean Hostname?), Foo. A field holds "
            "values only when an adapter fills it. See the fields with: octoxlabs devices fields, and which adapters "
            "fill one with: octoxlabs adapters list --mapping FIELD\n",
        ),
        (
            "Bogus = 1",
            "No devices match: the inventory has no field Bogus. A field holds values only when an adapter fills it. "
            "See the fields with: octoxlabs devices fields, and which adapters fill one with: octoxlabs adapters list "
            "--mapping FIELD\n",
        ),
        (
            "OS.Type = windows AND Category is EMPTY",
            "No devices match: the fields exist, but no record holds these values. = compares the whole value and its "
            "case; ~ finds a part of it in any case. See: octoxlabs help query-syntax\n",
        ),
        (
            "Specifics.aws-ec2.NoSuchKey = x",
            "No devices match the query. Specifics fields hold each adapter's own data, under the names the adapter "
            "gives them: see them in a record with: octoxlabs devices search QUERY -f Specifics --limit 1\n",
        ),
        ("web-zzz-01", NO_MATCH),
    ],
)
def test_a_query_that_finds_nothing_names_missing_fields(
    mocked: responses.RequestsMock, query: str, hint: str
) -> None:
    mocked.post(DEVICES_URL, json={"count": 0, "results": []})
    mocked.get(FIELD_MAP_URL, json=DEVICE_FIELDS)

    result = run("devices", "count", query)

    assert result.exit_code == 0, result.stderr
    assert result.stderr == hint


@pytest.mark.usefixtures("token_exchange")
def test_a_query_that_finds_nothing_with_all_says_where_to_look(mocked: responses.RequestsMock) -> None:
    mocked.post(DEVICES_URL, json={"count": 0, "results": [], "scroll_id": None})

    result = run("devices", "search", "Hostname ~ nothing", "--all")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == NO_MATCH
