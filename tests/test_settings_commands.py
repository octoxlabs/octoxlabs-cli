from __future__ import annotations

import json
import string
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.commands.settings import users
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

USERS_URL = f"{BASE_URL}/users/users"
GROUPS_URL = f"{BASE_URL}/users/groups"
PERMISSIONS_URL = f"{BASE_URL}/users/permissions"
ADAPTERS_URL = f"{BASE_URL}/adapters/adapters"


def user(**changes: Any) -> dict[str, Any]:
    return {
        "id": 7,
        "username": "jdoe",
        "email": "jdoe@example.com",
        "first_name": "John",
        "last_name": "Doe",
        "role": "normal",
        "is_active": True,
        "is_ldap": False,
        "groups": [{"id": 2, "name": "SOC"}],
        "last_login": None,
        **changes,
    }


def group(**changes: Any) -> dict[str, Any]:
    return {
        "id": 2,
        "name": "SOC",
        "user_count": 1,
        "is_protected": False,
        "permissions": [80],
        "hr_permissions": [permission()],
        "users": [{"id": 7, "username": "jdoe"}],
        "adapters": [{"id": 3, "name": "AWS EC2", "slug": "aws-ec2"}],
        **changes,
    }


def permission(**changes: Any) -> dict[str, Any]:
    return {"id": 80, "name": "Can view devices", "codename": "view_devices", "app": "users", **changes}


def page(*results: dict[str, Any]) -> dict[str, Any]:
    return {"count": len(results), "results": list(results)}


def search(url: str, text: str, *results: dict[str, Any], mocked: responses.RequestsMock) -> None:
    mocked.get(
        url, match=[matchers.query_param_matcher({"search": text, "page": "1", "size": "500"})], json=page(*results)
    )


def all_permissions(mocked: responses.RequestsMock, *permissions: dict[str, Any]) -> None:
    mocked.get(
        PERMISSIONS_URL,
        match=[matchers.query_param_matcher({"page": "1", "size": "500"})],
        json=page(*(permissions or (permission(), permission(id=81, codename="view_case", app="cases")))),
    )


def body_of(call: Any) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(call.request.body)
    return result


# -- users ----------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_list_users(mocked: responses.RequestsMock) -> None:
    mocked.get(
        USERS_URL,
        match=[matchers.query_param_matcher({"search": "jd", "role": "admin", "page": "1", "size": "20"})],
        json=page(user()),
    )

    result = run("settings", "users", "list", "-s", "jd", "--role", "ADMIN")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {
            "id": 7,
            "username": "jdoe",
            "name": "John Doe",
            "email": "jdoe@example.com",
            "role": "normal",
            "groups": ["SOC"],
            "is_active": True,
            "is_ldap": False,
            "last_login": None,
        }
    ]


@pytest.mark.usefixtures("token_exchange")
def test_get_a_user_by_id_or_username(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{USERS_URL}/7", json=user())
    search(USERS_URL, "jdoe", user(id=8, username="jdoe2"), user(), mocked=mocked)

    assert json.loads(run("settings", "users", "get", "7").stdout)["username"] == "jdoe"
    assert json.loads(run("settings", "users", "get", "jdoe").stdout)["id"] == 7


@pytest.mark.usefixtures("token_exchange")
def test_get_a_missing_user(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{USERS_URL}/9", status=404, json={"detail": "Not found."})
    search(USERS_URL, "nobody", mocked=mocked)

    by_id = run("settings", "users", "get", "9")
    by_name = run("settings", "users", "get", "nobody")

    assert (by_id.exit_code, by_name.exit_code) == (ExitCode.NOT_FOUND, ExitCode.NOT_FOUND)
    assert "No user has the id 9" in by_id.stderr
    assert "No user has the username nobody" in by_name.stderr
    assert "settings users list --search nobody" in by_name.stderr


@pytest.mark.usefixtures("token_exchange")
def test_create_a_user_with_a_generated_password(mocked: responses.RequestsMock) -> None:
    search(GROUPS_URL, "SOC", group(), mocked=mocked)
    created = mocked.post(USERS_URL, status=201, json=user(id=9, is_active=False, groups=[]))

    result = run(
        "settings", "users", "create", "jdoe", "--email", "jdoe@example.com", "--first-name", "John",
        "--last-name", "Doe", "-g", "SOC", "-g", "SOC",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    sent = body_of(created.calls[0])
    password = sent.pop("password")
    assert sent == {
        "username": "jdoe",
        "email": "jdoe@example.com",
        "first_name": "John",
        "last_name": "Doe",
        "password2": password,
        "group_ids": [2],
        "is_active": False,
    }
    assert json.loads(result.stdout)["password"] == password


@pytest.mark.usefixtures("token_exchange")
def test_create_says_the_user_is_inactive_and_shows_the_password_once(mocked: responses.RequestsMock) -> None:
    mocked.post(USERS_URL, status=201, json=user(id=9, is_active=False, groups=[]))

    result = run(
        "settings", "users", "create", "jdoe", "--email", "e", "--first-name", "J", "--last-name", "D",
        "--role", "auditor", "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].startswith("Created the user jdoe (id 9), inactive. An administrator activates it")
    assert lines[1].startswith("Its password, shown only now: ")


@pytest.mark.usefixtures("token_exchange")
def test_create_a_user_with_a_password_from_stdin(mocked: responses.RequestsMock) -> None:
    created = mocked.post(USERS_URL, status=201, json=user(groups=[]))

    result = run(
        "settings", "users", "create", "jdoe", "--email", "e", "--first-name", "J", "--last-name", "D",
        "--password-stdin", stdin="Secret!Pass12\n",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert body_of(created.calls[0])["password"] == "Secret!Pass12"
    assert "password" not in json.loads(result.stdout)


@pytest.mark.usefixtures("token_exchange")
def test_create_asks_for_the_password_at_a_terminal(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    created = mocked.post(USERS_URL, status=201, json=user(groups=[]))

    result = run(
        "settings", "users", "create", "jdoe", "--email", "e", "--first-name", "J", "--last-name", "D",
        "--password-stdin", stdin="Secret!Pass12\nSecret!Pass12\n",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert body_of(created.calls[0])["password2"] == "Secret!Pass12"


def test_create_refuses_an_empty_password() -> None:
    result = run(
        "settings", "users", "create", "jdoe", "--email", "e", "--first-name", "J", "--last-name", "D",
        "--password-stdin", stdin="\n",
    )  # fmt: skip

    assert result.exit_code == ExitCode.USAGE
    assert "the password is empty" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_create_an_ldap_user(mocked: responses.RequestsMock) -> None:
    created = mocked.post(USERS_URL, status=201, json=user(is_ldap=True, groups=[]))

    result = run(
        "settings", "users", "create", "jdoe", "--email", "e", "--first-name", "J", "--last-name", "D", "--ldap"
    )

    assert result.exit_code == 0, result.stderr
    sent = body_of(created.calls[0])
    assert sent["is_ldap"] is True
    assert "password" not in sent
    assert "password" not in json.loads(result.stdout)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--ldap", "--password-stdin"], "an LDAP user signs in"),
        (["--role", "auditor", "--group", "SOC"], "only normal users are in groups"),
    ],
)
def test_create_refuses_options_that_do_not_go_together(options: list[str], message: str) -> None:
    result = run(
        "settings", "users", "create", "jdoe", "--email", "e", "--first-name", "J", "--last-name", "D", *options
    )

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_generated_passwords_meet_the_server_rules() -> None:
    for _ in range(50):
        password = users.generate_password()
        assert len(password) == users.PASSWORD_LENGTH
        assert all(any(character in kind for character in password) for kind in users.PASSWORD_CLASSES)
        assert not any(character in string.whitespace for character in password)


@pytest.mark.usefixtures("token_exchange")
def test_update_a_user(mocked: responses.RequestsMock) -> None:
    search(USERS_URL, "jdoe", user(), mocked=mocked)
    search(GROUPS_URL, "Interns", {"id": 5, "name": "Interns"}, mocked=mocked)
    mocked.get(f"{GROUPS_URL}/2", json=group())
    updated = mocked.patch(f"{USERS_URL}/7", json=user(last_name="Roe", groups=[{"id": 5, "name": "Interns"}]))

    result = run(
        "settings", "users", "update", "jdoe", "--last-name", "Roe", "--add-group", "Interns", "--remove-group", "2",
        "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Updated the user jdoe\n"
    assert body_of(updated.calls[0]) == {"username": "jdoe", "last_name": "Roe", "group_ids": [5]}


@pytest.mark.usefixtures("token_exchange")
def test_deactivate_a_user(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{USERS_URL}/7", json=user())
    updated = mocked.patch(f"{USERS_URL}/7", json=user(is_active=False))

    result = run("settings", "users", "update", "7", "--deactivate", "--role", "auditor")

    assert result.exit_code == 0, result.stderr
    assert body_of(updated.calls[0]) == {"username": "jdoe", "role": "auditor", "is_active": False}


@pytest.mark.usefixtures("token_exchange")
def test_update_refuses_to_remove_a_group_the_user_is_not_in(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{USERS_URL}/7", json=user())
    mocked.get(f"{GROUPS_URL}/5", json=group(id=5, name="Interns"))

    result = run("settings", "users", "update", "7", "--remove-group", "5")

    assert result.exit_code == ExitCode.USAGE
    assert "jdoe is not in Interns" in result.stderr


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ([], "give at least one of"),
        (["--role", "auditor", "--add-group", "SOC"], "only normal users are in groups"),
    ],
)
def test_update_refuses_options(options: list[str], message: str) -> None:
    result = run("settings", "users", "update", "jdoe", *options)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete_users(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{USERS_URL}/7", json=user())
    search(USERS_URL, "jdoe", user(), mocked=mocked)
    search(USERS_URL, "asmith", user(id=8, username="asmith"), mocked=mocked)
    first = mocked.delete(f"{USERS_URL}/7", status=204)
    second = mocked.delete(f"{USERS_URL}/8", status=204)

    result = run("settings", "users", "delete", "7", "jdoe", "asmith", "--yes", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Deleted the users jdoe, asmith\n"
    assert (len(first.calls), len(second.calls)) == (1, 1)


@pytest.mark.usefixtures("token_exchange")
def test_delete_asks_first(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{USERS_URL}/7", json=user())

    result = run("settings", "users", "delete", "7")

    assert result.exit_code == ExitCode.USAGE
    assert "Deleting users needs a confirmation" in result.stderr


# -- groups ---------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_list_groups(mocked: responses.RequestsMock) -> None:
    mocked.get(
        GROUPS_URL,
        match=[matchers.query_param_matcher({"search": "SO", "page": "1", "size": "20"})],
        json=page({"id": 2, "name": "SOC", "user_count": 3, "is_protected": True}),
    )

    result = run("settings", "groups", "list", "-s", "SO")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [{"id": 2, "name": "SOC", "user_count": 3, "is_protected": True}]


@pytest.mark.usefixtures("token_exchange")
def test_get_a_group_by_name(mocked: responses.RequestsMock) -> None:
    search(GROUPS_URL, "SOC", {"id": 9, "name": "SOC Team"}, {"id": 2, "name": "SOC"}, mocked=mocked)
    mocked.get(f"{GROUPS_URL}/2", json=group())

    result = run("settings", "groups", "get", "SOC")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {
        "id": 2,
        "name": "SOC",
        "user_count": 1,
        "is_protected": False,
        "users": ["jdoe"],
        "adapters": ["AWS EC2"],
        "permissions": ["users.view_devices"],
    }


@pytest.mark.usefixtures("token_exchange")
def test_get_a_missing_group(mocked: responses.RequestsMock) -> None:
    search(GROUPS_URL, "Nope", mocked=mocked)
    mocked.get(f"{GROUPS_URL}/40", status=404, json={"detail": "Not found."})

    by_name = run("settings", "groups", "get", "Nope")
    by_id = run("settings", "groups", "get", "40")

    assert (by_name.exit_code, by_id.exit_code) == (ExitCode.NOT_FOUND, ExitCode.NOT_FOUND)
    assert "No group has the name Nope" in by_name.stderr
    assert "No group has the id 40" in by_id.stderr


@pytest.mark.usefixtures("token_exchange")
def test_create_a_group(mocked: responses.RequestsMock) -> None:
    all_permissions(mocked)
    mocked.post(
        GROUPS_URL,
        status=201,
        match=[matchers.json_params_matcher({"name": "SOC", "permissions": [80, 81]})],
        json={"id": 2, "name": "SOC"},
    )

    result = run(
        "settings", "groups", "create", "SOC", "--permission", "users.view_devices", "--permission", "view_case"
    )

    assert result.exit_code == 0, result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_create_a_group_without_permissions(mocked: responses.RequestsMock) -> None:
    mocked.post(
        GROUPS_URL,
        status=201,
        match=[matchers.json_params_matcher({"name": "SOC", "permissions": []})],
        json={"id": 2, "name": "SOC"},
    )

    result = run("settings", "groups", "create", "SOC", "-o", "table")

    assert result.stdout == "Created the group SOC (id 2)\n"


@pytest.mark.usefixtures("token_exchange")
def test_update_a_group(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{GROUPS_URL}/2", json=group())
    all_permissions(mocked)
    search(USERS_URL, "asmith", user(id=8, username="asmith"), mocked=mocked)
    mocked.get(f"{USERS_URL}/7", json=user())
    search(ADAPTERS_URL, "aws iam", {"id": 77, "name": "AWS IAM", "slug": "aws-iam"}, mocked=mocked)
    mocked.get(f"{ADAPTERS_URL}/3", json={"id": 3, "name": "AWS EC2", "slug": "aws-ec2"})
    updated = mocked.patch(f"{GROUPS_URL}/2", json=group(name="SOC Team"))

    result = run(
        "settings", "groups", "update", "2", "--name", "SOC Team",
        "--add-permission", "cases.view_case", "--remove-permission", "view_devices",
        "--add-user", "asmith", "--remove-user", "7",
        "--add-adapter", "aws iam", "--remove-adapter", "3", "-o", "table",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Updated the group SOC Team\n"
    assert body_of(updated.calls[0]) == {
        "name": "SOC Team",
        "permissions": [81],
        "user_ids": [8],
        "adapter_ids": [77],
    }


@pytest.mark.usefixtures("token_exchange")
def test_update_a_group_leaves_out_what_is_not_given(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{GROUPS_URL}/2", json=group())
    mocked.get(f"{USERS_URL}/8", json=user(id=8, username="asmith"))
    updated = mocked.patch(f"{GROUPS_URL}/2", json=group())

    result = run("settings", "groups", "update", "2", "--add-user", "8", "--add-user", "8")

    assert result.exit_code == 0, result.stderr
    assert body_of(updated.calls[0]) == {"user_ids": [7, 8]}


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--remove-user", "8"], "asmith is not in SOC"),
        (["--remove-adapter", "77"], "SOC does not have the adapter 77"),
        (["--remove-permission", "cases.view_case"], "SOC does not grant cases.view_case"),
    ],
)
def test_update_refuses_to_remove_what_the_group_does_not_have(
    mocked: responses.RequestsMock, options: list[str], message: str
) -> None:
    mocked.get(f"{GROUPS_URL}/2", json=group())
    mocked.get(f"{USERS_URL}/8", json=user(id=8, username="asmith"))
    mocked.get(f"{ADAPTERS_URL}/77", json={"id": 77, "name": "AWS IAM", "slug": "aws-iam"})
    all_permissions(mocked)
    mocked.assert_all_requests_are_fired = False

    result = run("settings", "groups", "update", "2", *options)

    assert result.exit_code == ExitCode.USAGE
    assert message.replace("asmith", "8") in result.stderr


def test_update_a_group_needs_a_change() -> None:
    result = run("settings", "groups", "update", "SOC")

    assert result.exit_code == ExitCode.USAGE
    assert "give at least one of --name" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_permissions_named_by_codename_alone_must_be_unique(mocked: responses.RequestsMock) -> None:
    all_permissions(mocked, permission(), permission(id=90, app="devices"))

    result = run("settings", "groups", "create", "SOC", "--permission", "view_devices")

    assert result.exit_code == ExitCode.USAGE
    assert "More than one permission is called view_devices: users.view_devices, devices.view_devices" in result.stderr
    assert "Name it with its app, such as users.view_devices" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_unknown_permission(mocked: responses.RequestsMock) -> None:
    all_permissions(mocked)

    result = run("settings", "groups", "create", "SOC", "--permission", "nope.view_nothing")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "settings permissions list --search view_nothing" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_unknown_adapter(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{GROUPS_URL}/2", json=group())
    search(ADAPTERS_URL, "nope", {"id": 4, "name": "Nope Plus", "slug": "nope-plus"}, mocked=mocked)
    mocked.get(f"{ADAPTERS_URL}/404", status=404, json={"detail": "Not found."})

    by_name = run("settings", "groups", "update", "2", "--add-adapter", "nope")
    by_id = run("settings", "groups", "update", "2", "--add-adapter", "404")

    assert (by_name.exit_code, by_id.exit_code) == (ExitCode.NOT_FOUND, ExitCode.NOT_FOUND)
    assert "No adapter has the slug or name nope" in by_name.stderr
    assert "No adapter has the id 404" in by_id.stderr


@pytest.mark.usefixtures("token_exchange")
def test_delete_groups(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{GROUPS_URL}/2", json=group(user_count=3))
    mocked.get(f"{GROUPS_URL}/5", json=group(id=5, name="Interns", user_count=0))
    mocked.delete(f"{GROUPS_URL}/2", status=204)
    mocked.delete(f"{GROUPS_URL}/5", status=204)

    result = run("settings", "groups", "delete", "2", "5", "-o", "table", stdin="y\n")

    assert result.exit_code == 0, result.stderr
    assert "Delete the groups SOC, Interns, with 3 members?" in result.stderr
    assert result.stdout.endswith("Deleted the groups SOC, Interns\n")


@pytest.mark.usefixtures("token_exchange")
def test_delete_a_group_without_members(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(f"{GROUPS_URL}/5", json=group(id=5, name="Interns", user_count=0))

    result = run("settings", "groups", "delete", "5", stdin="n\n")

    assert result.exit_code == 1
    assert "Delete the group Interns?" in result.stderr


# -- permissions ----------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("token_exchange")
def test_list_permissions(mocked: responses.RequestsMock) -> None:
    mocked.get(
        PERMISSIONS_URL,
        match=[matchers.query_param_matcher({"search": "device", "page": "1", "size": "20"})],
        json=page(permission(), permission(id=1, app="", codename="odd")),
    )

    result = run("settings", "permissions", "list", "-s", "device")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {"id": 80, "permission": "users.view_devices", "name": "Can view devices"},
        {"id": 1, "permission": "odd", "name": "Can view devices"},
    ]
