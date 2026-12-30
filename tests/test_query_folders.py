"""``octoxlabs queries folders``, and the folder options of ``octoxlabs queries``."""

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

FOLDERS_URL = f"{BASE_URL}/folders/queries"
QUERIES_URL = f"{BASE_URL}/queries/queries"


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


def folder(folder_id: str, name: str, *, parent: str | None = None, folders: int = 0, kind: int = 1) -> dict[str, Any]:
    return {
        "id": folder_id,
        "name": name,
        "parent": parent,
        "type": kind,
        "folder_count": folders,
        "item_count": 2,
        "created_by_full_name": "Ada Lovelace",
        "created_at": "2026-12-30T10:00:00+03:00",
    }


def saved(query_id: str, kind: int = 1) -> dict[str, Any]:
    return {"id": query_id, "name": f"Query {query_id}", "text": "*", "type": kind}


def page(folders: list[dict[str, Any]], queries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    entries = [{"type": "folder", "data": item} for item in folders]
    entries += [{"type": "item", "data": item} for item in queries or []]
    return {"count": len(entries), "results": entries}


@pytest.fixture
def tree(mocked: responses.RequestsMock) -> responses.RequestsMock:
    """Security/EDR for devices, and Admins twice: for devices and for users."""
    security = folder("s", "Security", folders=1)
    mocked.get(FOLDERS_URL, json=page([security, folder("a1", "Admins"), folder("a2", "Admins", kind=2)]))
    mocked.get(f"{FOLDERS_URL}/s", json=page([folder("e", "EDR", parent="s")]))
    return mocked


def body(expected: dict[str, Any]) -> list[Any]:
    return [matchers.json_params_matcher(expected, strict_match=True)]


def output(result: Any) -> Any:
    assert result.exit_code == 0, result.output + result.stderr
    return json.loads(result.stdout)


def error_text(result: Any) -> str:
    return " ".join(result.stderr.replace("│", " ").split())


# -- Folders ----------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("tree")
def test_list_shows_every_folder_with_its_path() -> None:
    first, second, *_ = output(run("queries", "folders", "list"))

    assert first["path"] == "Security"
    assert second == {
        "id": "e",
        "name": "EDR",
        "path": "Security/EDR",
        "inventory": "devices",
        "parent_id": "s",
        "folder_count": 0,
        "query_count": 2,
        "created_by": "Ada Lovelace",
        "created_at": "2026-12-30T10:00:00+03:00",
    }


def test_list_of_an_inventory(mocked: responses.RequestsMock) -> None:
    query = matchers.query_param_matcher({"type": "2"}, strict_match=False)
    mocked.get(FOLDERS_URL, match=[query], json=page([]))

    assert output(run("queries", "folders", "list", "-i", "users")) == []


def test_create_at_the_root(mocked: responses.RequestsMock) -> None:
    mocked.post(FOLDERS_URL, match=body({"name": "New", "type": 1}), status=201, json=folder("n", "New"))

    assert run("queries", "folders", "create", "New", "-o", "table").stdout == "Created the folder New as n\n"


def test_a_folder_in_another_is_of_the_same_inventory(tree: responses.RequestsMock) -> None:
    expected = {"name": "New", "type": 2, "parent": "a2"}
    tree.post(FOLDERS_URL, match=body(expected), status=201, json=folder("n", "New", parent="a2", kind=2))
    tree.remove(responses.GET, f"{FOLDERS_URL}/s")
    tree.replace(responses.GET, FOLDERS_URL, json=page([folder("a2", "Admins", kind=2)]))

    created = output(run("queries", "folders", "create", "Admins/New"))

    assert (created["path"], created["inventory"]) == ("Admins/New", "users")


def test_rename_keeps_the_path_and_the_counts(tree: responses.RequestsMock) -> None:
    answer = {**folder("e", "XDR", parent="s"), "item_count": 0}
    tree.patch(f"{FOLDERS_URL}/e", match=body({"name": "XDR"}), json=answer)

    renamed = output(run("queries", "folders", "rename", "/Security/EDR/", "XDR"))

    assert (renamed["path"], renamed["query_count"]) == ("Security/XDR", 2)


@pytest.mark.parametrize(("name", "message"), [("a/b", "cannot hold /"), (" ", "a folder needs a name")])
def test_names_a_folder_cannot_have(name: str, message: str) -> None:
    result = run("queries", "folders", "rename", "e", name)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


@pytest.mark.usefixtures("tree")
def test_a_path_of_several_folders() -> None:
    result = run("queries", "folders", "rename", "Admins", "Root")

    assert result.exit_code == ExitCode.USAGE
    assert "Several folders have the path Admins: a1 (devices), a2 (users)" in result.stderr
    assert "Give the folder's id." in result.stderr


@pytest.mark.usefixtures("tree")
def test_a_folder_that_is_not_there() -> None:
    result = run("queries", "folders", "delete", "EDR", "--yes", "-i", "devices")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert result.stderr == (
        "Error: There is no devices folder EDR\nHint: List them with: octoxlabs queries folders list\n"
    )


def deletion(mocked: responses.RequestsMock, queries: int = 1) -> None:
    entry = {
        "deleted": {
            "folders": [{"id": "e", "name": "EDR"}],
            "queries": [{"id": f"q{n}", "name": f"Query {n}", "folder_path": []} for n in range(queries)],
        },
        "affected": {"scheduled_reports": [{"id": 1, "name": "Weekly"}], "charts": []},
    }
    url = f"{FOLDERS_URL}/dependencies"
    mocked.post(url, match=body({"folder_ids": ["s"]}), json={"source_ids": [{"s": entry}]})


def test_delete_says_what_would_go_and_needs_yes(tree: responses.RequestsMock) -> None:
    deletion(tree, queries=22)

    result = run("queries", "folders", "delete", "Security")

    assert result.exit_code == ExitCode.USAGE
    assert "Folders in it: EDR\n" in result.stderr
    assert "Query 19 and 2 more\n" in result.stderr
    assert "These scheduled reports use its queries: Weekly\n" in result.stderr
    assert "charts" not in result.stderr
    assert (
        "Deleting the folder Security with 1 folder and 22 saved queries in it needs a confirmation" in result.stderr
    )


def test_delete_with_yes(tree: responses.RequestsMock) -> None:
    deletion(tree)
    tree.delete(f"{FOLDERS_URL}/s", status=204)

    result = run("queries", "folders", "delete", "s", "--yes")

    assert output(result) == {
        "id": "s",
        "path": "Security",
        "deleted": True,
        "folders": [{"id": "e", "name": "EDR"}],
        "queries": [{"id": "q0", "name": "Query 0"}],
    }
    assert result.stderr == ""


def test_delete_can_be_declined(tree: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    deletion(tree)

    result = run("queries", "folders", "delete", "Security", stdin="n\n")

    assert result.exit_code == 1
    assert "Delete the folder Security (s) with 1 folder and 1 saved query in it?" in result.stderr


# -- Queries in folders -----------------------------------------------------------------------------------------------


def test_list_the_queries_of_a_folder(tree: responses.RequestsMock) -> None:
    expected = matchers.query_param_matcher({"temporary": "false", "search": "x", "page": "1", "size": "500"})
    tree.get(f"{FOLDERS_URL}/e", match=[expected], json=page([folder("d", "Deep")], [saved("q"), saved("r")]))

    result = run("queries", "list", "--folder", "Security/EDR", "-s", "x", "-L", "1")

    assert [item["id"] for item in output(result)] == ["q"]
    assert "Showing 1 of 2 queries" in result.stderr


CREATE = ("queries", "create", "-n", "Q", "-t", "*", "--folder", "Security/EDR")


def test_create_a_query_in_a_folder(tree: responses.RequestsMock) -> None:
    tree.post(QUERIES_URL, status=201, json=saved("q"))
    tree.post(f"{FOLDERS_URL}/move", match=body({"target_folder_id": "e", "item_ids": ["q"]}), json={})

    assert output(run(*CREATE))["folder"] == "Security/EDR"


def test_a_mistyped_folder_saves_no_query(mocked: responses.RequestsMock) -> None:
    mocked.get(FOLDERS_URL, json=page([]))

    result = run(*CREATE)

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "There is no devices folder Security/EDR" in result.stderr


def test_a_query_saved_but_not_moved(tree: responses.RequestsMock) -> None:
    tree.post(QUERIES_URL, status=201, json=saved("q"))
    tree.post(f"{FOLDERS_URL}/move", status=400, json={"detail": "Target folder not found."})

    result = run(*CREATE)

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "Saved the query Query q as q, but could not put it in the folder Security/EDR" in result.stderr
    assert "octoxlabs queries move q --folder e" in result.stderr


def test_move_into_a_folder(tree: responses.RequestsMock) -> None:
    for query_id in ("q", "r"):
        tree.get(f"{QUERIES_URL}/{query_id}", json=saved(query_id))
    tree.post(f"{FOLDERS_URL}/move", match=body({"target_folder_id": "e", "item_ids": ["q", "r"]}), json={})

    result = run("queries", "move", "q,r", "q", "--folder", "Security/EDR")

    assert output(result) == {"moved": ["q", "r"], "folder": "Security/EDR"}


def test_move_out_of_folders(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{FOLDERS_URL}/move", match=body({"target_folder_id": None, "item_ids": ["q"]}), json={})

    assert run("queries", "move", "q", "--root", "-o", "table").stdout == "Moved 1 query out of their folders\n"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("q",), "give either --folder or --root"),
        (("q", "--root", "--folder", "x"), "give either --folder or --root"),
        ((",", "--root"), "give the id of a saved query"),
    ],
)
def test_move_usage_errors(arguments: tuple[str, ...], message: str) -> None:
    result = run("queries", "move", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in error_text(result)


def test_queries_of_several_inventories_do_not_share_a_folder(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{QUERIES_URL}/q", json=saved("q"))
    mocked.get(f"{QUERIES_URL}/r", json=saved("r", 2))

    result = run("queries", "move", "q", "r", "--folder", "Admins")

    assert result.exit_code == ExitCode.USAGE
    assert "devices, users" in error_text(result)
