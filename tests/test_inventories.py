from __future__ import annotations

import json

import pytest
import responses
import typer.main
from octoxlabs.models import Inventory
from octoxlabs.resources.inventory import _PATHS
from responses import matchers

from octoxlabs_cli import inventories
from octoxlabs_cli.app import app
from tests.conftest import BASE_URL, run


def test_every_inventory_has_a_command_group() -> None:
    assert {spec.inventory for spec in inventories.SPECS} == set(Inventory)
    assert {spec.name: spec.inventory for spec in inventories.SPECS} == inventories.NAMES


def test_aliases_name_their_inventory() -> None:
    aliases = {alias: spec.name for spec in inventories.SPECS for alias in spec.aliases}
    assert aliases == inventories.ALIASES


def test_the_groups_and_their_aliases_are_registered() -> None:
    names = set(typer.main.get_command(app).commands)  # type: ignore[attr-defined]
    assert {spec.name for spec in inventories.SPECS} | set(inventories.ALIASES) <= names


@pytest.mark.usefixtures("configured", "token_exchange")
@pytest.mark.parametrize("spec", inventories.SPECS, ids=lambda spec: spec.name)
def test_every_inventory_counts(mocked: responses.RequestsMock, spec: inventories.InventorySpec) -> None:
    mocked.post(
        f"{BASE_URL}{_PATHS[spec.inventory]}",
        match=[matchers.json_params_matcher({"query": spec.example_query, "index_id": None}, strict_match=False)],
        json={"count": 3, "results": []},
    )

    result = run(spec.name, "count", spec.example_query)

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"count": 3}


@pytest.mark.usefixtures("configured", "token_exchange")
def test_pqc_is_the_cryptography_inventory(mocked: responses.RequestsMock) -> None:
    mocked.post(f"{BASE_URL}{_PATHS[Inventory.CRYPTOGRAPHY]}", json={"count": 20, "results": []})

    result = run("pqc", "count", "-o", "table")

    assert result.stdout == "20 cryptographies\n"


def test_the_cryptography_group_mentions_pqc() -> None:
    assert "Also: octoxlabs pqc." in " ".join(run("cryptographies", "--help").stdout.split())
