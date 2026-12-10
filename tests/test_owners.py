"""Asset owners: ``settings owners``, ``queries owner`` and an inventory's ``owner``."""

from __future__ import annotations

import json
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

SOURCES_URL = f"{BASE_URL}/contexts/owner-sources"
RULES_URL = f"{BASE_URL}/contexts/owner-rules"
ASSIGNMENTS_URL = f"{BASE_URL}/contexts/owner-assignments"
USERS_URL = f"{BASE_URL}/users/users"
TEAMS_URL = f"{BASE_URL}/users/teams"
ME_URL = f"{BASE_URL}/api/me"
DEVICES_URL = f"{BASE_URL}/devices/devices"

ADA = {"id": 4, "username": "ada", "email": "ada@example.com"}
SOC = {"id": 2, "name": "SOC", "email": "soc@example.com"}
SOURCE = {"id": 1, "inventory": 1, "owner_field": "ManagedBy", "owner_group_field": ""}
RULE = {"id": 5, "query": {"id": "q-1", "name": "Linux", "type": 1}, "owner": ADA, "owner_group": SOC, "rank": "a"}
ASSIGNMENT = {"id": 9, "inventory": 1, "primary_key": "web-01", "owner": ADA, "owner_group": SOC}
OF_WEB_01 = {"inventory": "1", "primary_key": "web-01", "page": "1", "size": "1"}


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


def page(*results: Any) -> dict[str, Any]:
    return {"count": len(results), "results": list(results)}


def params(expected: dict[str, str]) -> list[Any]:
    return [matchers.query_param_matcher(expected)]


def body(expected: dict[str, Any]) -> list[Any]:
    return [matchers.json_params_matcher(expected, strict_match=True)]


def users(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{USERS_URL}/4", json=ADA | {"first_name": "Ada", "last_name": "Admin", "role": "admin"})


def teams(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{TEAMS_URL}/2", json=SOC | {"members": [], "member_count": 0})


# -- Sources --------------------------------------------------------------------------------------------------------


def test_list_sources(mocked: responses.RequestsMock) -> None:
    mocked.get(SOURCES_URL, json=page(SOURCE))

    result = run("settings", "owners", "sources", "list")

    assert json.loads(result.stdout) == [
        {"id": 1, "inventory": "devices", "owner_field": "ManagedBy", "team_field": None}
    ]


def test_set_a_source(mocked: responses.RequestsMock) -> None:
    mocked.get(SOURCES_URL, json=page(), match=params({"inventory": "2", "page": "1", "size": "1"}))
    mocked.post(
        SOURCES_URL,
        status=201,
        json=SOURCE | {"inventory": 2},
        match=body({"inventory": 2, "owner_field": "Manager", "owner_group_field": ""}),
    )

    result = run("settings", "owners", "sources", "set", "users", "--owner-field", "Manager", "--team-field", "",
                 "-o", "table")  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Set where the owners of users come from\n"


def test_set_a_source_with_a_wrong_field(mocked: responses.RequestsMock) -> None:
    mocked.get(SOURCES_URL, json=page(SOURCE))
    mocked.patch(f"{SOURCES_URL}/1", status=400, json={"owner_field": ["Pick a field of this inventory."]})

    result = run("settings", "owners", "sources", "set", "devices", "--owner-field", "Nope")

    assert result.exit_code == ExitCode.BAD_REQUEST
    assert "Pick a field of this inventory" in result.stderr
    assert "octoxlabs devices fields" in result.stderr


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["set", "devices"], "give --owner-field, --team-field or both"),
        (["set", "spaceships", "--owner-field", "X"], "unknown inventory spaceships"),
    ],
)
def test_source_usage_errors(arguments: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("settings", "owners", "sources", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_delete_a_source(mocked: responses.RequestsMock) -> None:
    mocked.get(SOURCES_URL, json=page(SOURCE))
    mocked.delete(f"{SOURCES_URL}/1", status=204)
    mocked.get(SOURCES_URL, json=page())

    deleted = run("settings", "owners", "sources", "delete", "devices", "--yes", "-o", "table")
    missing = run("settings", "owners", "sources", "delete", "devices", "--yes")

    assert deleted.stdout == "The devices copy no owner from their fields\n"
    assert missing.exit_code == ExitCode.NOT_FOUND


# -- Rules ----------------------------------------------------------------------------------------------------------


def test_list_rules(mocked: responses.RequestsMock) -> None:
    mocked.get(RULES_URL, json=page(RULE, RULE | {"id": 6, "owner": None}))

    rows = json.loads(run("settings", "owners", "rules", "list").stdout)

    assert [(row["position"], row["id"], row["query"], row["owner"], row["team"]) for row in rows] == [
        (1, 5, "Linux", "ada@example.com", "soc@example.com"),
        (2, 6, "Linux", None, "soc@example.com"),
    ]


@pytest.mark.parametrize(
    ("option", "sent"),
    [(["--after", "3"], {"after": 3}), (["--before", "3"], {"before": 3}), (["--last"], {})],
)
def test_move_a_rule(mocked: responses.RequestsMock, option: list[str], sent: dict[str, int]) -> None:
    mocked.post(f"{RULES_URL}/5/move", json=RULE, match=body(sent))

    result = run("settings", "owners", "rules", "move", "5", *option, "-o", "table")

    assert result.stdout == "Moved rule 5\n"


def test_move_a_rule_first(mocked: responses.RequestsMock) -> None:
    mocked.get(RULES_URL, json=page(RULE | {"id": 3}), match=params({"page": "1", "size": "1"}))
    mocked.post(f"{RULES_URL}/5/move", json=RULE, match=body({"before": 3}))
    mocked.get(RULES_URL, json=page(RULE), match=params({"page": "1", "size": "1"}))
    mocked.get(f"{RULES_URL}/5", json=RULE)

    moved = run("settings", "owners", "rules", "move", "5", "--first", "-o", "table")
    already = run("settings", "owners", "rules", "move", "5", "--first", "-o", "table")

    assert moved.stdout == "Moved rule 5\n"
    assert already.stdout == "Rule 5 is first already\n"


def test_move_needs_one_place(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("settings", "owners", "rules", "move", "5", "--first", "--last")

    assert result.exit_code == ExitCode.USAGE
    assert "give one of --after, --before, --first and --last" in result.stderr


def test_delete_a_rule(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{RULES_URL}/5", json=RULE)
    mocked.delete(f"{RULES_URL}/5", status=204)

    result = run("settings", "owners", "rules", "delete", "5", "--yes", "-o", "table")

    assert result.stdout == "Deleted rule 5\n"


def test_apply(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{RULES_URL}/apply", status=202, json={"detail": "The owners will be applied in the background."})
    mocked.post(f"{RULES_URL}/apply", status=202, json={})

    first = run("settings", "owners", "apply", "-o", "table")
    second = run("settings", "owners", "apply")

    assert first.stdout == "The owners will be applied in the background.\n"
    assert json.loads(second.stdout)["applying"] is True


# -- The rule of a saved query --------------------------------------------------------------------------------------


def test_query_owner_get(mocked: responses.RequestsMock) -> None:
    mocked.get(RULES_URL, json=page(RULE), match=params({"query": "q-1", "page": "1", "size": "1"}))
    mocked.get(RULES_URL, json=page(), match=params({"query": "q-2", "page": "1", "size": "1"}))

    found = json.loads(run("queries", "owner", "get", "q-1").stdout)
    missing = run("queries", "owner", "get", "q-2")

    assert (found["query_id"], found["inventory"], found["owner_user"]["name"]) == ("q-1", "devices", "ada")
    assert missing.exit_code == ExitCode.NOT_FOUND
    assert "octoxlabs queries owner set q-2" in missing.stderr


def test_query_owner_set_creates_the_rule(mocked: responses.RequestsMock) -> None:
    mocked.get(ME_URL, json={"id": 4, "username": "ada"})
    teams(mocked)
    mocked.get(RULES_URL, json=page())
    mocked.post(RULES_URL, status=201, json=RULE, match=body({"query": "q-1", "owner": 4, "owner_group": 2}))

    result = run("queries", "owner", "set", "q-1", "--user", "me", "--team", "2", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "The query Linux gives its records an owner\n"


def test_query_owner_set_changes_the_rule(mocked: responses.RequestsMock) -> None:
    mocked.get(RULES_URL, json=page(RULE))
    mocked.patch(f"{RULES_URL}/5", json=RULE, match=body({"owner_group": None}))

    result = run("queries", "owner", "set", "q-1", "--team", "none")

    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize(
    ("arguments", "stored", "message"),
    [
        (["--user", "none"], page(RULE | {"owner_group": None}), "an owner, a team or both must stay"),
        (["--user", "none"], page(), "an owner, a team or both must stay"),
    ],
)
def test_query_owner_set_usage_errors(
    mocked: responses.RequestsMock,
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    stored: dict[str, Any],
    message: str,
) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    mocked.get(RULES_URL, json=stored)

    result = run("queries", "owner", "set", "q-1", *arguments)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_query_owner_set_needs_an_option(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("queries", "owner", "set", "q-1")

    assert result.exit_code == ExitCode.USAGE
    assert "give --user, --team or both" in result.stderr


def test_query_owner_remove(mocked: responses.RequestsMock) -> None:
    mocked.get(RULES_URL, json=page(RULE))
    mocked.delete(f"{RULES_URL}/5", status=204)

    result = run("queries", "owner", "remove", "q-1", "--yes", "-o", "table")

    assert result.stdout == "The query Linux gives no owner\n"


# -- The owner of a record ------------------------------------------------------------------------------------------


def test_record_owner_get(mocked: responses.RequestsMock) -> None:
    mocked.post(
        f"{DEVICES_URL}/web-01",
        match=body({"fields": ["Owner", "OwnerGroup"]}),
        json={"Owner": "ada@example.com", "OwnerGroup": ""},
    )
    mocked.get(ASSIGNMENTS_URL, json=page(ASSIGNMENT), match=params(OF_WEB_01))

    result = run("devices", "owner", "get", "web-01")

    assert json.loads(result.stdout) == {
        "record": "web-01",
        "inventory": "devices",
        "owner": "ada@example.com",
        "team": None,
        "picked_by_hand": True,
        "picked_owner": {"id": 4, "name": "ada", "email": "ada@example.com"},
        "picked_team": {"id": 2, "name": "SOC", "email": "soc@example.com"},
    }


def test_record_owner_set_several(mocked: responses.RequestsMock) -> None:
    users(mocked)
    sent = {"inventory": 1, "asset_ids": ["web-01", "web-02"], "owner": 4}
    second = ASSIGNMENT | {"primary_key": "web-02", "owner_group": None}
    mocked.post(ASSIGNMENTS_URL, status=201, json=[ASSIGNMENT, second], match=body(sent))

    result = run("devices", "owner", "set", "web-01", "web-02", "web-01", "--user", "4")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {"record": "web-01", "owner": "ada@example.com", "team": "soc@example.com"},
        {"record": "web-02", "owner": "ada@example.com", "team": None},
    ]
    assert "Picked the owner of 2 devices" in result.stderr


def test_record_owner_set_one_keeps_what_is_not_given(mocked: responses.RequestsMock) -> None:
    teams(mocked)
    mocked.get(ASSIGNMENTS_URL, json=page(ASSIGNMENT), match=params(OF_WEB_01))
    mocked.post(
        ASSIGNMENTS_URL,
        status=201,
        json=[ASSIGNMENT],
        match=body({"inventory": 1, "asset_ids": ["web-01"], "owner": 4, "owner_group": 2}),
    )
    mocked.get(ASSIGNMENTS_URL, json=page(ASSIGNMENT | {"owner": None}), match=params(OF_WEB_01))
    mocked.post(
        ASSIGNMENTS_URL,
        status=201,
        json=[ASSIGNMENT],
        match=body({"inventory": 1, "asset_ids": ["web-01"], "owner_group": 2}),
    )
    mocked.get(ASSIGNMENTS_URL, json=page(), match=params(OF_WEB_01))
    mocked.post(ASSIGNMENTS_URL, status=201, json=[ASSIGNMENT])

    kept = run("devices", "owner", "set", "web-01", "--team", "2", "-o", "table")
    without_owner = run("devices", "owner", "set", "web-01", "--team", "2")
    new = run("devices", "owner", "set", "web-01", "--team", "2")

    assert kept.exit_code == 0, kept.stderr
    assert "Picked the owner of 1 record" in kept.stderr
    assert (without_owner.exit_code, new.exit_code) == (0, 0)


def test_record_owner_set_usage_errors(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    mocked.get(ASSIGNMENTS_URL, json=page(ASSIGNMENT | {"owner_group": None}), match=params(OF_WEB_01))

    nothing = run("devices", "owner", "set", "web-01")
    nobody = run("devices", "owner", "set", "web-01", "--user", "none")

    assert nothing.exit_code == ExitCode.USAGE
    assert "give --user, --team or both" in nothing.stderr
    assert nobody.exit_code == ExitCode.USAGE
    assert "an owner, a team or both must stay" in nobody.stderr


def test_record_owner_remove(mocked: responses.RequestsMock) -> None:
    mocked.get(ASSIGNMENTS_URL, json=page(ASSIGNMENT), match=params(OF_WEB_01))
    mocked.delete(f"{ASSIGNMENTS_URL}/9", status=204)
    mocked.get(ASSIGNMENTS_URL, json=page(), match=params(OF_WEB_01))

    removed = run("devices", "owner", "remove", "web-01", "--yes", "-o", "table")
    missing = run("devices", "owner", "remove", "web-01", "--yes")

    assert removed.stdout == "Took back the owner picked for web-01\n"
    assert missing.exit_code == ExitCode.NOT_FOUND
    assert "octoxlabs settings owners --help" in missing.stderr
