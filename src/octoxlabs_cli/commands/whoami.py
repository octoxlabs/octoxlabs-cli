"""``octoxlabs whoami``: the user the API token acts as."""

from __future__ import annotations

from typing import Any

import typer
from octoxlabs.models import CurrentUser

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.output import Output, OutputFormat
from octoxlabs_cli.state import get_state

EPILOG = """[bold]Examples[/bold]

  octoxlabs whoami
  octoxlabs whoami -o json

The token acts with this user's role, groups and permissions. Tables show how many
permissions the user has; JSON lists them, with the company's internal name as company_schema.
"""


def record(user: CurrentUser, url: str) -> dict[str, Any]:
    """The user as the command shows it."""
    return {
        "url": url,
        "id": user.id,
        "username": user.username,
        "name": user.full_name,
        "email": user.email,
        "role": user.role,
        "groups": [group.name for group in user.groups],
        "company": user.company_name,
        "company_schema": user.company_schema,
        "is_company_admin": user.is_company_admin,
        "is_ldap": user.is_ldap,
        "otp_enabled": user.otp_enabled,
        "all_adapters": user.all_adapters,
        "adapters": user.adapters,
        "permissions": user.permissions,
    }


def whoami(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the user the API token belongs to, with its role and groups."""
    state = get_state(ctx)
    out = Output.choose(output)
    client = state.client

    data = record(client.me(), client.base_url)
    if out.format is OutputFormat.TABLE:
        # A few hundred permission names make a table unreadable; JSON keeps the full list.
        data["permissions"] = len(data["permissions"])
        if data["all_adapters"]:
            data["adapters"] = "all"
        # The schema is the tenant's internal name, public for the root company: no name for people to read. A
        # server that does not return the company's name leaves the row out rather than show the schema instead.
        del data["company_schema"]
        if data["company"] is None:
            del data["company"]
    out.object(data)
