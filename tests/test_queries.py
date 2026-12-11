from __future__ import annotations

import json
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

QUERIES_URL = f"{BASE_URL}/queries/queries"
DEVICES_URL = f"{BASE_URL}/devices/devices"


def saved(query_id: str = "68d3dcf0-d6fd", query_type: int = 1, **changes: Any) -> dict[str, Any]:
    return {
        "id": query_id,
        "name": "Azure machines",
        "text": "Adapters = azure",
        "description": "",
        "type": query_type,
        "is_public": True,
        "temporary": False,
        "count": 17,
        "tag": [4],
        "tag_names": "cloud, azure",
        "user_full_name": "Admin Octoxlabs",
        "created_at": "2026-12-01T10:00:00+03:00",
        "updated_at": "2026-12-02T10:00:00+03:00",
        **changes,
    }


@pytest.mark.usefixtures("token_exchange")
def test_list_hides_temporary_queries(mocked: responses.RequestsMock) -> None:
    mocked.get(
        QUERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "20", "temporary": "false"})],
        json={"count": 1, "results": [saved()]},
    )

    result = run("queries", "list")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {
            "id": "68d3dcf0-d6fd",
            "name": "Azure machines",
            "inventory": "devices",
            "text": "Adapters = azure",
            "description": "",
            "is_public": True,
            "is_temporary": False,
            "count": 17,
            "tags": ["cloud", "azure"],
            "tag_ids": [4],
            "owner": "Admin Octoxlabs",
            "created_at": "2026-12-01T10:00:00+03:00",
            "updated_at": "2026-12-02T10:00:00+03:00",
        }
    ]


@pytest.mark.usefixtures("token_exchange")
def test_list_filters(mocked: responses.RequestsMock) -> None:
    mocked.get(
        QUERIES_URL,
        match=[
            matchers.query_param_matcher(
                {"page": "1", "size": "5", "temporary": "true", "type": "4", "search": "log4j"}
            )
        ],
        json={"count": 9, "results": [saved(query_type=4)] * 5},
    )

    result = run("queries", "list", "-i", "Vulnerabilities", "-s", "log4j", "--temporary", "-L", "5", "-o", "jsonl")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[0])["inventory"] == "vulnerabilities"
    assert result.stderr == "Showing 5 of 9 queries. Use --page 2, --limit N or --all to see more.\n"


@pytest.mark.usefixtures("token_exchange")
def test_list_all(mocked: responses.RequestsMock) -> None:
    mocked.get(
        QUERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "500", "temporary": "false"})],
        json={"count": 1, "results": [saved()]},
    )
    result = run("queries", "list", "--all", "-o", "jsonl")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""


@pytest.mark.usefixtures("token_exchange")
def test_pqc_names_the_cryptography_inventory(mocked: responses.RequestsMock) -> None:
    mocked.get(
        QUERIES_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "20", "temporary": "false", "type": "14"})],
        json={"count": 0, "results": []},
    )
    result = run("queries", "list", "--inventory", "PQC")
    assert result.exit_code == 0, result.stderr


def test_an_unknown_inventory_is_a_usage_error() -> None:
    result = run("queries", "list", "--inventory", "printers")
    assert result.exit_code == ExitCode.USAGE
    assert "unknown inventory printers" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_get(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/68d3dcf0-d6fd", json=saved())
    result = run("queries", "get", "68d3dcf0-d6fd")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["text"] == "Adapters = azure"


@pytest.mark.usefixtures("token_exchange")
def test_create(mocked: responses.RequestsMock) -> None:
    mocked.post(
        QUERIES_URL,
        match=[
            matchers.json_params_matcher(
                {
                    "name": "Admins",
                    "text": "IsAdmin = true",
                    "type": 2,
                    "description": "Every admin",
                    "is_public": False,
                    "tag": [3, 5, 6],
                }
            )
        ],
        json=saved("a1b2c3d4-e5f6", 2, name="Admins", text="IsAdmin = true", is_public=False),
        status=201,
    )

    result = run(
        "queries",
        "create",
        "-n",
        "Admins",
        "-t",
        "IsAdmin = true",
        "-i",
        "users",
        "-d",
        "Every admin",
        "--private",
        "--tag",
        "3",
        "--tag",
        "5, 6",
        "-o",
        "table",
    )

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Saved the query Admins as a1b2c3d4-e5f6\n"


@pytest.mark.usefixtures("token_exchange")
def test_create_runs_against_devices_by_default(mocked: responses.RequestsMock) -> None:
    mocked.post(
        QUERIES_URL,
        match=[
            matchers.json_params_matcher({"name": "Azure", "text": "Adapters = azure", "type": 1, "is_public": True})
        ],
        json=saved(),
        status=201,
    )
    result = run("queries", "create", "--name", "Azure", "--text", "Adapters = azure")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["inventory"] == "devices"


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--text", "Category = Server"), "a saved query needs a name"),
        (("--name", "Servers"), "a saved query needs a query"),
    ],
)
def test_create_needs_a_name_and_a_query(args: tuple[str, ...], message: str) -> None:
    result = run("queries", "create", *args)
    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_update_sends_only_what_changes(mocked: responses.RequestsMock) -> None:
    mocked.patch(
        f"{QUERIES_URL}/68d3dcf0-d6fd",
        match=[matchers.json_params_matcher({"text": "Adapters = aws", "is_public": False})],
        json=saved(text="Adapters = aws", is_public=False),
    )

    result = run("queries", "update", "68d3dcf0-d6fd", "--text", "Adapters = aws", "--private", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Updated the query Azure machines\n"


def test_update_needs_a_change() -> None:
    result = run("queries", "update", "68d3dcf0-d6fd")
    assert result.exit_code == ExitCode.USAGE
    assert "give at least one of" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete_with_yes(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/68d3dcf0-d6fd", json=saved())
    mocked.delete(f"{QUERIES_URL}/68d3dcf0-d6fd", status=204)

    result = run("queries", "delete", "68d3dcf0-d6fd", "--yes")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"id": "68d3dcf0-d6fd", "name": "Azure machines", "deleted": True}


@pytest.mark.usefixtures("token_exchange")
def test_delete_without_a_terminal_needs_yes(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/68d3dcf0-d6fd", json=saved())

    result = run("queries", "delete", "68d3dcf0-d6fd")

    assert result.exit_code == ExitCode.USAGE
    assert result.stderr == "Error: Deleting a saved query needs a confirmation\nHint: Pass --yes to go on.\n"


@pytest.mark.usefixtures("token_exchange")
def test_delete_asks_at_a_terminal(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{QUERIES_URL}/68d3dcf0-d6fd", json=saved())

    result = run("queries", "delete", "68d3dcf0-d6fd", stdin="n\n")

    assert result.exit_code == 1
    assert "Delete the saved query Azure machines (68d3dcf0-d6fd)?" in result.stderr


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("args", "sent"),
    [
        ((), "Adapters = azure"),
        (("Category = Server",), "(Adapters = azure) AND (Category = Server)"),
    ],
)
def test_search_with_a_saved_query(mocked: responses.RequestsMock, args: tuple[str, ...], sent: str) -> None:
    mocked.get(f"{QUERIES_URL}/68d3dcf0-d6fd", json=saved())
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher({"query": sent}, strict_match=False)],
        json={"count": 0, "results": []},
    )

    result = run("devices", "search", *args, "--query-id", "68d3dcf0-d6fd")

    assert result.exit_code == 0, result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_count_with_a_saved_query(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/68d3dcf0-d6fd", json=saved())
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher({"query": "Adapters = azure", "size": 0}, strict_match=False)],
        json={"count": 17, "results": []},
    )

    result = run("devices", "count", "-q", "68d3dcf0-d6fd")

    assert json.loads(result.stdout) == {"count": 17}


@pytest.mark.usefixtures("token_exchange")
def test_a_saved_query_without_text_adds_nothing(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/68d3dcf0-d6fd", json=saved(text=""))
    mocked.post(
        DEVICES_URL,
        match=[matchers.json_params_matcher({"query": "Category = Server"}, strict_match=False)],
        json={"count": 0, "results": []},
    )
    result = run("devices", "search", "Category = Server", "-q", "68d3dcf0-d6fd")
    assert result.exit_code == 0, result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_a_saved_query_of_another_inventory(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/683fdc76-ab5b", json=saved("683fdc76-ab5b", 2, name="Outsourced"))

    result = run("devices", "search", "-q", "683fdc76-ab5b")

    assert result.exit_code == ExitCode.USAGE
    assert result.stderr == (
        "Error: The saved query Outsourced (683fdc76-ab5b) searches the users inventory, not devices\n"
        "Hint: Search with it with: octoxlabs users search --query-id 683fdc76-ab5b\n"
    )


@pytest.mark.usefixtures("token_exchange")
def test_a_saved_query_of_an_unknown_inventory(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/0a0a0a0a-0a0a", json=saved("0a0a0a0a-0a0a", 99, name="Future"))

    result = run("devices", "count", "-q", "0a0a0a0a-0a0a")

    assert result.exit_code == ExitCode.USAGE
    assert result.stderr == (
        "Error: The saved query Future (0a0a0a0a-0a0a) searches an inventory this version of the CLI does not know, "
        "not devices\n"
    )


@pytest.mark.usefixtures("token_exchange")
def test_an_unknown_saved_query(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/nope", status=404, json={"detail": "No Query matches the given query."})

    result = run("devices", "search", "-q", "nope")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert result.stderr == (
        "Error: No saved query has the id nope\nHint: List them with: octoxlabs queries list --inventory devices\n"
    )
