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

RELATIONS_URL = f"{BASE_URL}/devices/relations"
RECOMMENDATIONS_URL = f"{BASE_URL}/devices/recommendations"


def relation(**changes: Any) -> dict[str, Any]:
    return {"id": 4, "primary": "web-01", "hostnames": ["web-01", "WEB01"], "note": None, **changes}


def recommendation(**changes: Any) -> dict[str, Any]:
    return {
        "Id": "LiQo",
        "key": ["10.0.0.4"],
        "type": ["ip"],
        "hostnames": ["web-01", "WEB01", "web-01.local"],
        "is_merged": False,
        **changes,
    }


# -- relations ----------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_list_relations(mocked: responses.RequestsMock) -> None:
    mocked.get(
        RELATIONS_URL,
        match=[matchers.query_param_matcher({"search": "web", "ordering": "-primary", "page": "1", "size": "20"})],
        json={"count": 1, "results": [relation()]},
    )

    result = run("devices", "relations", "list", "-s", "web", "--sort=-primary")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [{"id": 4, "primary": "web-01", "hostnames": ["web-01", "WEB01"], "note": ""}]


def test_list_relations_sorts_by_id_or_primary() -> None:
    result = run("devices", "relations", "list", "--sort", "hostnames")
    assert result.exit_code == ExitCode.USAGE
    assert "is not a field to sort by" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_get_a_relation(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{RELATIONS_URL}/4", json=relation(note="Same"))
    assert json.loads(run("devices", "relations", "get", "4").stdout)["note"] == "Same"


@pytest.mark.usefixtures("token_exchange")
def test_create_a_relation(mocked: responses.RequestsMock) -> None:
    mocked.post(
        RELATIONS_URL,
        match=[matchers.json_params_matcher({"hostnames": ["web-01", "WEB01"], "primary": "web-01", "note": "Same"})],
        json=relation(note="Same"),
        status=201,
    )

    result = run(
        "devices", "relations", "create", "web-01", "WEB01", "--primary", "web-01", "-n", "Same", "-o", "table"
    )

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Created the relation 4 of 2 devices\n"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["web-01", "--primary", "web-01"], "two or more hostnames"),
        (["web-01", "web-01", "--primary", "web-01"], "two or more hostnames"),
        (["web-01", "WEB01", "--primary", "web-02"], "web-02 is not one of the hostnames"),
    ],
)
def test_create_checks_the_hostnames(arguments: list[str], message: str) -> None:
    result = run("devices", "relations", "create", *arguments)
    assert result.exit_code == ExitCode.USAGE
    assert message in " ".join(result.stderr.split())


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("body", "error", "hint"),
    [
        (
            {"hostnames": ["web-01"], "relations": ["7"]},
            "Error: web-01 already belongs to relation 7; a hostname can be in one relation only",
            "Hint: See it with: octoxlabs devices relations get 7",
        ),
        (
            {"hostnames": ["web-01", "WEB01"], "relations": ["7", "8"]},
            "Error: web-01, WEB01 already belong to relation 7, 8; a hostname can be in one relation only",
            "Hint: See it with: octoxlabs devices relations get 7",
        ),
        (
            {"missing_hostnames": ["WEB01"]},
            "Error: No device of the last discovery has the hostname WEB01",
            "Hint: Find hostnames with: octoxlabs devices search -f Hostname",
        ),
    ],
)
def test_create_explains_what_the_server_refused(
    mocked: responses.RequestsMock, body: dict[str, Any], error: str, hint: str
) -> None:
    mocked.post(RELATIONS_URL, status=400, json=body)

    result = run("devices", "relations", "create", "web-01", "WEB01", "--primary", "web-01")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert result.stderr == f"{error}\n{hint}\n"


@pytest.mark.usefixtures("token_exchange")
def test_other_refusals_keep_the_server_s_reason(mocked: responses.RequestsMock) -> None:
    mocked.post(RELATIONS_URL, status=400, json={"non_field_errors": ["Something else."]})

    result = run("devices", "relations", "create", "web-01", "WEB01", "--primary", "web-01")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "Something else." in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_update_adds_and_removes_hostnames(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{RELATIONS_URL}/4", json=relation())
    mocked.get(f"{RELATIONS_URL}/4", json=relation())
    mocked.patch(
        f"{RELATIONS_URL}/4",
        match=[matchers.json_params_matcher({"hostnames": ["web-01", "web-01.local"], "primary": "web-01.local"})],
        json=relation(hostnames=["web-01", "web-01.local"], primary="web-01.local"),
    )

    result = run(
        "devices", "relations", "update", "4", "--remove", "WEB01", "--add", "web-01.local", "--add", "web-01",
        "--primary", "web-01.local", "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Updated the relation 4\n"


@pytest.mark.usefixtures("token_exchange")
def test_update_the_note(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{RELATIONS_URL}/4", json=relation())
    mocked.patch(
        f"{RELATIONS_URL}/4",
        match=[matchers.json_params_matcher({"hostnames": ["web-01", "WEB01"], "primary": "web-01", "note": "Same"})],
        json=relation(note="Same"),
    )
    assert run("devices", "relations", "update", "4", "--note", "Same").exit_code == 0


@pytest.mark.usefixtures("token_exchange")
def test_update_removes_only_hostnames_of_the_relation(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{RELATIONS_URL}/4", json=relation())

    result = run("devices", "relations", "update", "4", "--remove", "web-02")

    assert result.exit_code == ExitCode.USAGE
    assert "web-02 is not in relation 4" in result.stderr


def test_update_needs_a_change() -> None:
    result = run("devices", "relations", "update", "4")
    assert result.exit_code == ExitCode.USAGE
    assert "give at least one of" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_relation(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{RELATIONS_URL}/4", json=relation())
    mocked.delete(f"{RELATIONS_URL}/4", status=204)

    result = run("devices", "relations", "delete", "4", "--yes", "-o", "table")

    assert result.stdout == "Deleted the relation 4\n"


@pytest.mark.usefixtures("token_exchange")
def test_delete_relations(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{RELATIONS_URL}/bulk-delete", match=[matchers.json_params_matcher({"ids": [4, 5]})], status=204)

    result = run("devices", "relations", "delete", "4", "5", "4", "--yes")

    assert json.loads(result.stdout) == {"deleted": [4, 5]}


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_relation_asks_first(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{RELATIONS_URL}/4", json=relation())

    result = run("devices", "relations", "delete", "4", stdin="n\n")

    assert result.exit_code == 1
    assert "Delete the relation 4 of web-01, WEB01?" in result.stderr


def test_delete_relations_asks_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)

    result = run("devices", "relations", "delete", "4", "5", stdin="n\n")

    assert result.exit_code == 1
    assert "Delete the relations 4, 5?" in result.stderr


# -- merge recommendations ----------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_list_recommendations(mocked: responses.RequestsMock) -> None:
    mocked.get(
        RECOMMENDATIONS_URL,
        match=[matchers.query_param_matcher({"text": "type = ip", "page": "1", "size": "20"})],
        json={"count": 1, "results": [recommendation()]},
    )

    result = run("devices", "merge-recommendations", "list", "type = ip")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {"id": "LiQo", "key_types": ["ip"], "keys": ["10.0.0.4"], "hostnames": ["web-01", "WEB01", "web-01.local"]}
    ]


@pytest.mark.usefixtures("token_exchange")
def test_merge_a_recommendation(mocked: responses.RequestsMock) -> None:
    mocked.get(RECOMMENDATIONS_URL, json={"count": 1, "results": [recommendation()]})
    mocked.post(
        RELATIONS_URL,
        match=[
            matchers.json_params_matcher(
                {"hostnames": ["web-01", "WEB01", "web-01.local"], "primary": "web-01", "merge_id": "LiQo"}
            )
        ],
        json=relation(hostnames=["web-01", "WEB01", "web-01.local"]),
        status=201,
    )

    result = run("devices", "merge-recommendations", "merge", "LiQo", "--primary", "web-01", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Merged 3 devices as web-01 in relation 4\n"


@pytest.mark.usefixtures("token_exchange")
def test_merge_some_hostnames(mocked: responses.RequestsMock) -> None:
    mocked.get(RECOMMENDATIONS_URL, json={"count": 1, "results": [recommendation()]})
    mocked.post(
        RELATIONS_URL,
        match=[
            matchers.json_params_matcher(
                {"hostnames": ["web-01", "WEB01"], "primary": "WEB01", "note": "Same", "merge_id": "LiQo"}
            )
        ],
        json=relation(primary="WEB01"),
        status=201,
    )

    result = run(
        "devices", "merge-recommendations", "merge", "LiQo", "-P", "WEB01", "--hostname", "web-01",
        "--hostname", "WEB01", "-n", "Same",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--primary", "web-02"], "web-02 is not one of the hostnames to merge"),
        (["--primary", "web-01", "--hostname", "web-02"], "web-02 is not in the recommendation"),
    ],
)
def test_merge_checks_the_hostnames(mocked: responses.RequestsMock, arguments: list[str], message: str) -> None:
    mocked.get(RECOMMENDATIONS_URL, json={"count": 1, "results": [recommendation()]})

    result = run("devices", "merge-recommendations", "merge", "LiQo", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in " ".join(result.stderr.split())


@pytest.mark.usefixtures("token_exchange")
def test_merge_an_unknown_recommendation(mocked: responses.RequestsMock) -> None:
    mocked.get(RECOMMENDATIONS_URL, json=[])

    result = run("devices", "merge-recommendations", "merge", "nope", "--primary", "web-01")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No merge recommendation has the id nope" in result.stderr


def test_only_devices_have_relations() -> None:
    assert run("users", "relations", "list").exit_code == ExitCode.USAGE
