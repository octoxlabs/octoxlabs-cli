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

    data = output(run("companies", "get", "4", "-o", "json"))

    assert data["name"] == "acme"
    assert data["domains"] == [
        {"id": 8, "domain": "acme.example.com", "company_id": 4, "company": "acme", "primary": True},
        {"id": 9, "domain": "acme.local", "company_id": 4, "company": "acme", "primary": False},
    ]


def test_get_by_name_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(COMPANIES_URL, json=page(company(5, "acme-labs"), company()), match=params(search="acme"))
    mocked.get(DOMAINS_URL, json=page(domain(9, "acme.local"), domain(8, "acme.example.com", primary=True)))

    result = run("companies", "get", "acme", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert "acme.local, acme.example.com (primary)" in result.stdout


def test_get_without_domains_as_a_table(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{COMPANIES_URL}/4", json=company())
    mocked.get(DOMAINS_URL, json=page())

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
    for args in (("companies",), ("companies", "list"), ("companies", "get"), ("companies", "domains", "list")):
        text = " ".join(run(*args, "--help").stdout.split())
        assert "the main host" in text, args
