from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pytest
import responses
import typer
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.commands.contexts import parse_expiry
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

TAGS_URL = f"{BASE_URL}/contexts/tags"
NOTES_URL = f"{BASE_URL}/contexts/notes"
NOTE_OF_WEB_01 = {"inventory": "1", "primary_key": "web-01", "page": "1", "size": "1"}


def tag(**changes: Any) -> dict[str, Any]:
    return {
        "id": 7,
        "tag": "prod",
        "inventory": 1,
        "description": "Production",
        "asset_ids": ["web-01", "web-02"],
        "query_count": 1,
        "asset_count": 5,
        "expired_date": None,
        **changes,
    }


def note(**changes: Any) -> dict[str, Any]:
    return {"id": 3, "note": "Decommission in Q1", "primary_key": "web-01", "inventory": 1, **changes}


# -- devices tags -------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_add_a_tag_to_records(mocked: responses.RequestsMock) -> None:
    mocked.post(
        TAGS_URL,
        match=[
            matchers.json_params_matcher(
                {
                    "tag": "prod",
                    "inventory": 1,
                    "asset_ids": ["web-01", "web-02"],
                    "description": "Production",
                    "expired_date": "2027-01-31T00:00:00+00:00",
                }
            )
        ],
        json=tag(expired_date="2027-01-31T00:00:00Z"),
        status=201,
    )

    result = run(
        "devices",
        "tags",
        "add",
        "web-01",
        "web-02",
        "--tag",
        "prod",
        "-d",
        "Production",
        "--expires",
        "2027-01-31T00:00+00:00",
    )

    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == {
        "id": 7,
        "name": "prod",
        "inventory": "devices",
        "description": "Production",
        "record_count": 5,
        "attached_count": 2,
        "attached_to": ["web-01", "web-02"],
        "query_count": 1,
        "expires_at": "2027-01-31T00:00:00+00:00",
    }


@pytest.mark.usefixtures("token_exchange")
def test_add_says_which_record_was_tagged(mocked: responses.RequestsMock) -> None:
    mocked.post(TAGS_URL, json=tag(), status=201)
    result = run("devices", "tags", "add", "web-01", "-t", "prod", "-o", "table")
    assert result.stdout == "Tagged web-01 with prod\n"


@pytest.mark.usefixtures("token_exchange")
def test_add_warns_that_an_existing_tag_kept_its_description(mocked: responses.RequestsMock) -> None:
    mocked.post(TAGS_URL, json=tag(description="Production"), status=201)

    result = run("devices", "tags", "add", "web-01", "web-02", "-t", "prod", "-d", "Other", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Tagged 2 devices with prod\n"
    assert "already existed and kept its description and expiry" in " ".join(result.stderr.split())
    assert "octoxlabs tags update 7" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_add_warns_that_an_existing_tag_kept_its_expiry(mocked: responses.RequestsMock) -> None:
    mocked.post(TAGS_URL, json=tag(), status=201)
    result = run("devices", "tags", "add", "web-01", "-t", "prod", "--expires", "2027-01-31T00:00:00Z")
    assert "already existed" in result.stderr


def test_add_needs_a_record_and_a_tag() -> None:
    assert run("devices", "tags", "add", "--tag", "prod").exit_code == ExitCode.USAGE
    assert run("devices", "tags", "add", "web-01").exit_code == ExitCode.USAGE


@pytest.mark.usefixtures("token_exchange")
def test_remove_a_tag_from_records(mocked: responses.RequestsMock) -> None:
    for record in ("web-01", "web-02"):
        mocked.post(
            f"{TAGS_URL}/delete",
            match=[matchers.json_params_matcher({"tag": "prod", "inventory": 1, "asset_id": record})],
            status=204,
        )

    result = run("devices", "tags", "remove", "web-01", "web-02", "--tag", "prod")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"tag": "prod", "inventory": "devices", "removed_from": ["web-01", "web-02"]}


@pytest.mark.usefixtures("token_exchange")
def test_remove_an_unknown_tag(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{TAGS_URL}/delete", status=404, json={"detail": "No Tag matches the given query."})

    result = run("devices", "tags", "remove", "web-01", "--tag", "nope", "-o", "table")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert result.stderr == (
        "Error: The devices inventory has no tag nope\nHint: List them with: octoxlabs tags list --inventory devices\n"
    )


# -- devices notes ------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_get_a_note(mocked: responses.RequestsMock) -> None:
    mocked.get(NOTES_URL, match=[matchers.query_param_matcher(NOTE_OF_WEB_01)], json={"count": 1, "results": [note()]})

    result = run("devices", "notes", "get", "web-01")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {
        "id": 3,
        "record": "web-01",
        "inventory": "devices",
        "text": "Decommission in Q1",
    }


@pytest.mark.usefixtures("token_exchange")
def test_a_record_without_a_note(mocked: responses.RequestsMock) -> None:
    mocked.get(NOTES_URL, json={"count": 0, "results": []})

    result = run("devices", "notes", "get", "web-01")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert result.stderr == (
        "Error: web-01 has no note\nHint: Write one with: octoxlabs devices notes set web-01 TEXT\n"
    )


@pytest.mark.usefixtures("token_exchange")
def test_set_a_note(mocked: responses.RequestsMock) -> None:
    mocked.get(NOTES_URL, json={"count": 0, "results": []})
    mocked.post(
        NOTES_URL,
        match=[matchers.json_params_matcher({"note": "Keep", "primary_key": "web-01", "inventory": 1})],
        json=note(note="Keep"),
        status=201,
    )

    result = run("devices", "notes", "set", "web-01", "Keep", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Wrote the note of web-01\n"


def test_set_needs_text() -> None:
    result = run("devices", "notes", "set", "web-01", "  ")
    assert result.exit_code == ExitCode.USAGE
    assert "a note needs text" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_note(mocked: responses.RequestsMock) -> None:
    mocked.get(NOTES_URL, json={"count": 1, "results": [note()]})
    mocked.delete(f"{NOTES_URL}/3", status=204)

    result = run("devices", "notes", "delete", "web-01", "--yes")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["deleted"] is True


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_note_asks_first(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(NOTES_URL, json={"count": 1, "results": [note()]})

    result = run("devices", "notes", "delete", "web-01", stdin="n\n")

    assert result.exit_code == 1
    assert "Delete the note of web-01: 'Decommission in Q1'?" in result.stderr


# -- tags ---------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_list_tags(mocked: responses.RequestsMock) -> None:
    mocked.get(
        TAGS_URL,
        match=[matchers.query_param_matcher({"inventory": "14", "search": "pq", "page": "1", "size": "20"})],
        json={"count": 1, "results": [tag(inventory=14)]},
    )

    result = run("tags", "list", "-i", "pqc", "-s", "pq")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)[0]["inventory"] == "cryptographies"


@pytest.mark.usefixtures("token_exchange")
def test_get_a_tag(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{TAGS_URL}/7", json=tag())
    result = run("tags", "get", "7")
    assert json.loads(result.stdout)["attached_to"] == ["web-01", "web-02"]


@pytest.mark.usefixtures("token_exchange")
def test_create_a_tag(mocked: responses.RequestsMock) -> None:
    mocked.post(
        TAGS_URL,
        match=[matchers.json_params_matcher({"tag": "admins", "inventory": 2, "description": "Admins"})],
        json=tag(id=9, tag="admins", inventory=2, asset_ids=[]),
        status=201,
    )

    result = run("tags", "create", "admins", "--inventory", "users", "-d", "Admins", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Created the tag admins as 9\n"


@pytest.mark.usefixtures("token_exchange")
def test_create_a_device_tag_by_default(mocked: responses.RequestsMock) -> None:
    mocked.post(
        TAGS_URL, match=[matchers.json_params_matcher({"tag": "prod", "inventory": 1})], json=tag(), status=201
    )
    assert run("tags", "create", "prod").exit_code == 0


@pytest.mark.usefixtures("token_exchange")
def test_update_a_tag(mocked: responses.RequestsMock) -> None:
    mocked.patch(
        f"{TAGS_URL}/7",
        match=[matchers.json_params_matcher({"tag": "production"})],
        json=tag(tag="production"),
    )
    result = run("tags", "update", "7", "--name", "production", "-o", "table")
    assert result.stdout == "Updated the tag production\n"


def test_update_needs_a_change() -> None:
    result = run("tags", "update", "7")
    assert result.exit_code == ExitCode.USAGE
    assert "give at least one of" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_tag(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{TAGS_URL}/7", json=tag())
    mocked.delete(f"{TAGS_URL}/7", status=204)

    result = run("tags", "delete", "7", "--yes")

    assert json.loads(result.stdout) == {"id": 7, "name": "prod", "deleted": True}


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_tag_asks_first(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{TAGS_URL}/7", json=tag(inventory=99))

    result = run("tags", "delete", "7", stdin="n\n")

    assert result.exit_code == 1
    assert "Delete the tag prod and take it off 5 records?" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_tag_without_a_terminal_needs_yes(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{TAGS_URL}/7", json=tag())
    result = run("tags", "delete", "7")
    assert result.exit_code == ExitCode.USAGE


# -- dates --------------------------------------------------------------------------------------------------------


def test_parse_expiry() -> None:
    assert parse_expiry(None) is None
    assert parse_expiry("2027-01-31T18:00:00+00:00") == datetime.fromisoformat("2027-01-31T18:00:00+00:00")
    local = parse_expiry("2027-01-31")
    assert local is not None
    assert local.tzinfo is not None
    assert (local.year, local.month, local.day, local.hour) == (2027, 1, 31, 0)


def test_parse_expiry_refuses_what_is_not_a_date() -> None:
    with pytest.raises(typer.BadParameter, match="is not a date"):
        parse_expiry("next week")
