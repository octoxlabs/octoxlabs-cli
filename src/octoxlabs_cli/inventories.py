"""The inventories on the command line: their names, such as ``devices``, and how their commands describe them."""

from __future__ import annotations

import dataclasses
from typing import Final

import typer
from octoxlabs.models import Inventory

NAMES: Final[dict[str, Inventory]] = {
    "devices": Inventory.DEVICE,
    "users": Inventory.USER,
    "applications": Inventory.APPLICATION,
    "vulnerabilities": Inventory.VULNERABILITY,
    "certificates": Inventory.CERTIFICATE,
    "services": Inventory.SERVICE,
    "source-codes": Inventory.SOURCE_CODE,
    "ais": Inventory.AI,
    "domains": Inventory.DOMAIN,
    "licenses": Inventory.LICENSE,
    "policies": Inventory.POLICY,
    "webapps": Inventory.WEBAPP,
    "data": Inventory.DATA,
    "cryptographies": Inventory.CRYPTOGRAPHY,
}
ALIASES: Final[dict[str, str]] = {"pqc": "cryptographies"}
"""Other names for some inventories, such as the one the web interface shows."""
_BY_INVENTORY: Final = {inventory: name for name, inventory in NAMES.items()}


def name_of(inventory: Inventory | None) -> str | None:
    """The command-line name of an inventory, such as ``devices``."""
    return _BY_INVENTORY.get(inventory) if inventory is not None else None


def parse(name: str | None) -> Inventory | None:
    """The inventory a command-line name stands for; a usage error for an unknown name."""
    if name is None:
        return None
    try:
        key = name.strip().lower()
        return NAMES[ALIASES.get(key, key)]
    except KeyError:
        raise typer.BadParameter(
            f"unknown inventory {name}; use {', '.join(NAMES)}", param_hint="--inventory"
        ) from None


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class InventorySpec:
    """How an inventory appears on the command line."""

    inventory: Inventory
    name: str
    """The command group and the plural noun, such as ``devices``."""
    record_id: str
    """What identifies a record, for ``get``, such as ``HOSTNAME``."""
    record_id_help: str
    example_query: str
    example_fields: tuple[str, ...]
    example_id: str


DEVICES = InventorySpec(
    inventory=Inventory.DEVICE,
    name="devices",
    record_id="HOSTNAME",
    record_id_help="The device's hostname.",
    example_query="OS.Type = Windows",
    example_fields=("Hostname", "OS.Type", "IpAddresses"),
    example_id="web-01",
)
