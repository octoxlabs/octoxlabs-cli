"""The names the command line gives the inventories, such as ``devices``."""

from __future__ import annotations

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
