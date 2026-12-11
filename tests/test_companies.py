"""``octoxlabs companies``."""

from __future__ import annotations

import json
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

COMPANIES_URL = f"{BASE_URL}/companies/companies"
DOMAINS_URL = f"{BASE_URL}/companies/domains"
ADMINS_URL = f"{BASE_URL}/companies/admins"
USERS_URL = f"{BASE_URL}/users/users"
NOT_A_ROUTE = "<!doctype html><title>Not Found</title>"


@pytest.fixture(autouse=True)
def exchange_the_token(request: pytest.FixtureRequest) -> None:
    if "mocked" in request.fixturenames:
        request.getfixturevalue("token_exchange")


def company(company_id: int = 4, name: str = "acme", **fields: Any) -> dict[str, Any]:
    return {
        "id": company_id,
        "name": name,
        "domain": f"{name}.example.com",
        "is_active": True,
        "is_constant": False,
        "is_inherited": False,
    } | fields


def domain(domain_id: int, name: str, *, primary: bool = False, company_id: int = 4) -> dict[str, Any]:
    return {"id": domain_id, "domain": name, "tenant": company_id, "tenant_name": "acme", "is_primary": primary}


def admin(admin_id: int = 7, username: str = "ayse", company_id: int = 4) -> dict[str, Any]:
    return {
        "id": admin_id,
        "company": company_id,
        "original_user": 5,
        "company_name": "acme",
        "username": username,
        "company_domain": "acme.example.com",
    }


def page(*items: dict[str, Any]) -> dict[str, Any]:
    return {"count": len(items), "next": None, "previous": None, "results": list(items)}


def params(**expected: str) -> list[Any]:
    return [matchers.query_param_matcher(expected, strict_match=False)]


def output(result: Any) -> Any:
    assert result.exit_code == 0, result.output + result.stderr
    return json.loads(result.stdout)


def test_list(mocked: responses.RequestsMock) -> None:
    mocked.get(COMPANIES_URL, json=page(company(1, "main", is_constant=True), company()), match=params(search="a"))

    assert output(run("companies", "list", "--search", "a", "-o", "json")) == [
        {"id": 1, "name": "main", "domain": "main.example.com", "active": True, "main": True},
        {"id": 4, "name": "acme", "domain": "acme.example.com", "active": True, "main": False},
    ]


def test_get_by_id_with_domains(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{COMPANIES_URL}/4", json=company())
    mocked.get(
        DOMAINS_URL,
        json=page(domain(8, "acme.example.com", primary=True), domain(9, "acme.local")),
        match=params(tenant="4"),
    )
    mocked.get(ADMINS_URL, json=page(admin()), match=params(company="4"))

    data = output(run("companies", "get", "4", "-o", "json"))

    assert data["admins"] == [{"id": 7, "username": "ayse", "user_id": 5}]

    assert data["name"] == "acme"
    assert data["domains"] == [
        {"id": 8, "domain": "acme.example.com", "company_id": 4, "company": "acme", "primary": True},
        {"id": 9, "domain": "acme.local", "company_id": 4, "company": "acme", "primary": False},
    ]


def test_get_by_name_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(COMPANIES_URL, json=page(company(5, "acme-labs"), company()), match=params(search="acme"))
    mocked.get(DOMAINS_URL, json=page(domain(9, "acme.local"), domain(8, "acme.example.com", primary=True)))
    mocked.get(ADMINS_URL, json=page(admin(), admin(8, "mehmet")))

    result = run("companies", "get", "acme", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "acme.local, acme.example.com (primary)" in result.stdout
    assert "ayse, mehmet" in result.stdout


def test_get_without_domains_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{COMPANIES_URL}/4", json=company())
    mocked.get(DOMAINS_URL, json=page())
    mocked.get(ADMINS_URL, json=page())

    result = run("companies", "get", "4", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "domains" in result.stdout


def test_get_an_unknown_name(mocked: responses.RequestsMock) -> None:
    mocked.get(COMPANIES_URL, json=page(company(5, "acme-labs")))

    result = run("companies", "get", "acme")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No company is named 'acme'" in result.stderr
    assert "octoxlabs companies list" in result.stderr


def test_get_an_unknown_id_is_not_blamed_on_the_host(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{COMPANIES_URL}/9", status=404, json={"detail": "No Company matches the given query."})

    result = run("companies", "get", "9")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No Company matches the given query." in result.stderr
    assert "main host" not in result.stderr


@pytest.mark.parametrize(
    ("args", "url"),
    [
        (("companies", "list"), COMPANIES_URL),
        (("companies", "get", "4"), f"{COMPANIES_URL}/4"),
        (("companies", "domains", "list"), DOMAINS_URL),
        (("companies", "admins", "list"), ADMINS_URL),
    ],
)
def test_a_company_host_is_explained(mocked: responses.RequestsMock, args: tuple[str, ...], url: str) -> None:
    mocked.get(url, status=404, body=NOT_A_ROUTE, content_type="text/html")

    result = run(*args)

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "Company commands work only on the main host" in result.stderr
    assert "Set OCTOXLABS_URL to the main host's address." in result.stderr


def test_domains_of_a_company(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{COMPANIES_URL}/4", json=company())
    mocked.get(
        DOMAINS_URL, json=page(domain(8, "acme.example.com", primary=True)), match=params(tenant="4", search="acme")
    )

    rows = output(run("companies", "domains", "list", "--company", "4", "--search", "acme", "-o", "json"))

    assert rows == [{"id": 8, "domain": "acme.example.com", "company_id": 4, "company": "acme", "primary": True}]


def test_every_domain_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(DOMAINS_URL, json=page(domain(8, "acme.example.com", primary=True)))

    result = run("companies", "domains", "list", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "acme.example.com" in result.stdout


def test_help_says_where_to_run_them() -> None:
    for args in (
        ("companies",),
        ("companies", "list"),
        ("companies", "get"),
        ("companies", "domains", "list"),
        ("companies", "domains", "add"),
        ("companies", "domains", "update"),
        ("companies", "domains", "delete"),
        ("companies", "admins", "list"),
    ):
        text = " ".join(run(*args, "--help").stdout.split())
        assert "the main host" in text, args


def test_add_a_domain(mocked: responses.RequestsMock) -> None:
    mocked.get(COMPANIES_URL, json=page(company()), match=params(search="acme"))
    mocked.post(
        DOMAINS_URL,
        status=201,
        json=domain(10, "acme.test"),
        match=[matchers.json_params_matcher({"domain": "acme.test", "tenant": 4, "is_primary": False})],
    )

    result = run("companies", "domains", "add", " acme.test ", "--company", "acme", "-o", "table")

    assert (result.exit_code, result.stdout) == (0, "Added acme.test to acme\n")


def test_rename_a_domain(mocked: responses.RequestsMock) -> None:
    mocked.get(DOMAINS_URL, json=page(domain(9, "acme.local")), match=params(search="acme.local"))
    mocked.patch(
        f"{DOMAINS_URL}/9",
        json=domain(9, "acme.lan"),
        match=[matchers.json_params_matcher({"domain": "acme.lan"})],
    )

    assert (
        output(run("companies", "domains", "update", "acme.local", "--rename", "acme.lan", "-o", "json"))["domain"]
        == "acme.lan"
    )


def test_move_a_domain(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DOMAINS_URL}/9", json=domain(9, "acme.local"))
    mocked.get(f"{COMPANIES_URL}/6", json=company(6, "globex"))
    mocked.patch(
        f"{DOMAINS_URL}/9",
        json=domain(9, "acme.local", company_id=6),
        match=[matchers.json_params_matcher({"tenant": 6})],
    )

    assert output(run("companies", "domains", "update", "9", "-c", "6", "-o", "json"))["company_id"] == 6


def test_update_needs_a_change() -> None:
    result = run("companies", "domains", "update", "9")

    assert result.exit_code == ExitCode.USAGE
    assert "give --rename or --company" in result.stderr


@pytest.mark.parametrize("command", ["update", "delete"])
def test_a_primary_domain_is_left_to_the_web_interface(mocked: responses.RequestsMock, command: str) -> None:
    mocked.get(f"{DOMAINS_URL}/8", json=domain(8, "acme.example.com", primary=True))

    result = run(
        "companies",
        "domains",
        command,
        "8",
        "--rename" if command == "update" else "--yes",
        *(["x.example"] if command == "update" else []),
    )

    assert result.exit_code == ExitCode.PERMISSION_DENIED
    assert "acme.example.com is the primary domain of acme" in result.stderr
    assert "web interface" in result.stderr


def test_an_unknown_domain_name(mocked: responses.RequestsMock) -> None:
    mocked.get(DOMAINS_URL, json=page(domain(9, "acme.localhost")))

    result = run("companies", "domains", "delete", "acme.local", "--yes")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "No domain is named 'acme.local'" in result.stderr


def test_delete_a_domain(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DOMAINS_URL}/9", json=domain(9, "acme.local"))
    mocked.delete(f"{DOMAINS_URL}/9", status=204)

    assert output(run("companies", "domains", "delete", "9", "--yes", "-o", "json")) == {"deleted": [9]}


def test_delete_a_domain_asks_first(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{DOMAINS_URL}/9", json=domain(9, "acme.local"))

    result = run("companies", "domains", "delete", "9")

    assert result.exit_code == ExitCode.USAGE
    assert "Removing a domain needs a confirmation" in result.stderr


def test_list_admins(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{COMPANIES_URL}/4", json=company())
    mocked.get(f"{USERS_URL}/5", json={"id": 5, "username": "ayse"})
    mocked.get(ADMINS_URL, json=page(admin()), match=params(company="4", original_user="5", search="ay"))

    rows = output(run("companies", "admins", "list", "-c", "4", "-u", "5", "-s", "ay", "-o", "json"))

    assert rows == [{"id": 7, "username": "ayse", "user_id": 5, "company": "acme", "company_id": 4}]
