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
    "products": Inventory.PRODUCT,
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
    title: str = ""
    """How the group's help names the inventory, when it differs from ``name``, such as ``PQC (cryptography)``."""
    aliases: tuple[str, ...] = ()
    """Other command names for the group, such as ``pqc``; they are left out of the help."""


_PRIMARY_KEY = "the PrimaryKey field of its records"

DEVICES = InventorySpec(
    inventory=Inventory.DEVICE,
    name="devices",
    title="device",
    record_id="HOSTNAME",
    record_id_help="The device's hostname.",
    example_query="OS.Type = Windows",
    example_fields=("Hostname", "OS.Type", "IpAddresses"),
    example_id="web-01",
)
USERS = InventorySpec(
    inventory=Inventory.USER,
    name="users",
    title="user",
    record_id="ID",
    record_id_help=f"The user's id: {_PRIMARY_KEY}.",
    example_query="Domain = example.com",
    example_fields=("PrimaryKey", "Email", "LastLogOnTime"),
    example_id="jdoe@example",
)
APPLICATIONS = InventorySpec(
    inventory=Inventory.APPLICATION,
    name="applications",
    title="application",
    record_id="ID",
    record_id_help="The application's id: the Id field of its search results.",
    example_query="Publisher = Microsoft Corporation",
    example_fields=("Name", "Version", "Count"),
    example_id="5f3a9c21",
)
VULNERABILITIES = InventorySpec(
    inventory=Inventory.VULNERABILITY,
    name="vulnerabilities",
    title="vulnerability",
    record_id="CVE",
    record_id_help="The vulnerability's id: the Id field of its records, such as a CVE id.",
    example_query="MaxSeverity = Critical",
    example_fields=("Id", "MaxScore", "ApplicationCount"),
    example_id="CVE-2024-3094",
)
CERTIFICATES = InventorySpec(
    inventory=Inventory.CERTIFICATE,
    name="certificates",
    title="certificate",
    record_id="NAME",
    record_id_help="The certificate's name: the Name field of its records.",
    example_query="ExpiryStatus = expired",
    example_fields=("Name", "ExpiryDate", "IssuerCN"),
    example_id="www.example.com",
)
SERVICES = InventorySpec(
    inventory=Inventory.SERVICE,
    name="services",
    title="cloud service",
    record_id="ID",
    record_id_help=f"The service's id: {_PRIMARY_KEY}.",
    example_query="ServiceType = Application",
    example_fields=("Name", "ServiceType", "Region"),
    example_id="billing-api-4808f2",
)
SOURCE_CODES = InventorySpec(
    inventory=Inventory.SOURCE_CODE,
    name="source-codes",
    title="source code",
    record_id="ID",
    record_id_help=f"The repository's id: {_PRIMARY_KEY}.",
    example_query="PrimaryLanguage = Python",
    example_fields=("RepositoryName", "DefaultBranch", "LastCommitDate"),
    example_id="platform_backend_1f0c2d4e",
)
AIS = InventorySpec(
    inventory=Inventory.AI,
    name="ais",
    title="AI",
    record_id="ID",
    record_id_help=f"The AI asset's id: {_PRIMARY_KEY}.",
    example_query="ModelName = gpt-5-mini",
    example_fields=("Name", "ModelName", "ModelVersion"),
    example_id="10.0.10.73-8080-mcp",
)
DOMAINS = InventorySpec(
    inventory=Inventory.DOMAIN,
    name="domains",
    title="domain",
    record_id="ID",
    record_id_help=f"The domain record's id: {_PRIMARY_KEY}.",
    example_query="Type = CNAME",
    example_fields=("Name", "Type", "Content"),
    example_id="domain-www.example.com",
)
LICENSES = InventorySpec(
    inventory=Inventory.LICENSE,
    name="licenses",
    title="license",
    record_id="ID",
    record_id_help=f"The license's id: {_PRIMARY_KEY}.",
    example_query="Status = Enabled",
    example_fields=("Name", "Used", "Total"),
    example_id="606b54a9-78d8-4298-ad8b-df6ef4481c80",
)
POLICIES = InventorySpec(
    inventory=Inventory.POLICY,
    name="policies",
    title="policy",
    record_id="ID",
    record_id_help=f"The policy rule's id: {_PRIMARY_KEY}.",
    example_query="Action = Allow AND IsInternetFacing = true",
    example_fields=("RuleName", "Action", "DestinationPort"),
    example_id="7d886068dc46c44ad288c32b9b605334",
)
WEBAPPS = InventorySpec(
    inventory=Inventory.WEBAPP,
    name="webapps",
    title="web application",
    record_id="ID",
    record_id_help=f"The web application's id: {_PRIMARY_KEY}.",
    example_query="Protocol = HTTPS",
    example_fields=("Name", "Url", "WafDevice"),
    example_id="shop-frontend",
)
DATA = InventorySpec(
    inventory=Inventory.DATA,
    name="data",
    record_id="ID",
    record_id_help=f"The data record's id: {_PRIMARY_KEY}.",
    example_query="IsPublic = true",
    example_fields=("Name", "Path", "RepositoryName"),
    example_id="9372928fa77bc319a31f390699e3aa05",
)
CRYPTOGRAPHIES = InventorySpec(
    inventory=Inventory.CRYPTOGRAPHY,
    name="cryptographies",
    title="PQC (cryptography)",
    aliases=("pqc",),
    record_id="ID",
    record_id_help=f"The cryptographic asset's id: {_PRIMARY_KEY}.",
    example_query="QuantumRisk = vulnerable",
    example_fields=("Name", "Algorithm", "KeySize"),
    example_id="tls:10.0.10.140:443",
)
PRODUCTS = InventorySpec(
    inventory=Inventory.PRODUCT,
    name="products",
    title="Internal Products",
    record_id="ID",
    record_id_help=f"The product's id: {_PRIMARY_KEY}.",
    example_query="VulnerabilityCount > 0",
    example_fields=("DeviceHostname", "Product", "Version"),
    example_id="web-01:nginx",
)

SPECS: Final[tuple[InventorySpec, ...]] = (
    DEVICES,
    USERS,
    APPLICATIONS,
    VULNERABILITIES,
    CERTIFICATES,
    SERVICES,
    SOURCE_CODES,
    AIS,
    DOMAINS,
    LICENSES,
    POLICIES,
    WEBAPPS,
    DATA,
    CRYPTOGRAPHIES,
    PRODUCTS,
)
"""Every inventory, in the order the web interface lists them."""
