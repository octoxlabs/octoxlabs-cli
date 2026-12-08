"""``octoxlabs settings groups`` and ``permissions``: what normal users may do, and which adapters' records they see.

A normal user has the permissions of its groups and sees the records of its groups' adapters. Administrators and
auditors are in no group. Built-in groups are protected: they cannot be renamed, given other permissions or
adapters, or deleted, though their members can change.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Any

import typer
from octoxlabs.models import Group, Permission

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="groups",
    help="Groups of normal users: the permissions they grant and the adapters whose records their members see.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
permissions_app = typer.Typer(
    name="permissions",
    help="The permissions groups can grant.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

COLUMNS = (
    Column("id", "ID"),
    Column("name", "Name"),
    Column("user_count", "Users"),
    Column("is_protected", "Protected"),
)
PERMISSION_COLUMNS = (
    Column("id", "ID"),
    Column("permission", "Permission"),
    Column("name", "Description"),
)

GroupArgument = Annotated[str, typer.Argument(metavar="GROUP", help="The group's id or name.")]
SearchOption = Annotated[str | None, typer.Option("--search", "-s", show_default=False, help="Only those with this.")]


def _many(option: str, metavar: str, what: str) -> Any:
    return typer.Option(option, metavar=metavar, show_default=False, help=what)


def record(group: Group) -> dict[str, Any]:
    """A group in a list."""
    return {"id": group.id, "name": group.name, "user_count": group.user_count, "is_protected": group.is_protected}


def detail(group: Group) -> dict[str, Any]:
    """A group with its members, adapters and permissions."""
    return {
        **record(group),
        "users": [user.name for user in group.users],
        "adapters": [adapter.name for adapter in group.adapters],
        "permissions": sorted(lookup.permission_name(permission) for permission in group.permissions),
    }


def permission_record(permission: Permission) -> dict[str, Any]:
    """A permission as the commands show it."""
    return {"id": permission.id, "permission": lookup.permission_name(permission), "name": permission.name}


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings groups list
  octoxlabs settings groups list --search SOC
""",
)
def list_groups(
    ctx: typer.Context,
    search: SearchOption = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List groups. The search matches group and permission names."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    groups = get_state(ctx).client.groups
    listing = Listing(lambda page, size: groups.list(search=search, page=page, size=size), window)
    shown = out.rows((record(group) for group in listing), COLUMNS)
    mention_more(out, listing.total, shown, "groups", window)


@app.command(
    "get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings groups get SOC\n  octoxlabs settings groups get 2\n"
)
def get_group(ctx: typer.Context, group: GroupArgument, output: OutputOption = None) -> None:
    """Show a group, with its members, adapters and permissions."""
    out = Output.choose(output)
    out.object(detail(lookup.group(get_state(ctx).client, group)))


@app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings groups create SOC
  octoxlabs settings groups create SOC --permission users.view_devices --permission cases.view_case

Add members and adapters with: octoxlabs settings groups update GROUP --add-user USER --add-adapter ADAPTER
Permissions are named app.codename; list them with: octoxlabs settings permissions list
""",
)
def create_group(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(metavar="NAME", help="The group's name.")],
    permission: Annotated[
        list[str] | None, _many("--permission", "PERMISSION", "A permission to grant, as app.codename.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Create a group."""
    out = Output.choose(output)
    client = get_state(ctx).client
    permission_ids = lookup.Permissions.fetch(client).ids(permission) if permission else []
    group = client.groups.create(name=name, permission_ids=permission_ids)
    out.object(record(group), summary=f"Created the group {group.name} (id {group.id})")


@app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings groups update SOC --add-user jdoe --remove-user asmith
  octoxlabs settings groups update SOC --add-permission users.view_devices
  octoxlabs settings groups update SOC --add-adapter active-directory --name "SOC Team"

Members are normal users; administrators and auditors are in no group.
""",
)
def update_group(
    ctx: typer.Context,
    group: GroupArgument,
    name: Annotated[str | None, typer.Option(show_default=False, help="A new name.")] = None,
    add_permission: Annotated[
        list[str] | None, _many("--add-permission", "PERMISSION", "A permission to grant, as app.codename.")
    ] = None,
    remove_permission: Annotated[
        list[str] | None, _many("--remove-permission", "PERMISSION", "A permission to take away.")
    ] = None,
    add_user: Annotated[list[str] | None, _many("--add-user", "USER", "A user to add, by username or id.")] = None,
    remove_user: Annotated[list[str] | None, _many("--remove-user", "USER", "A user to take out.")] = None,
    add_adapter: Annotated[
        list[str] | None, _many("--add-adapter", "ADAPTER", "An adapter whose records members see, by slug or id.")
    ] = None,
    remove_adapter: Annotated[
        list[str] | None, _many("--remove-adapter", "ADAPTER", "An adapter to take away.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change a group. Only the options given change."""
    out = Output.choose(output)
    if not (
        name is not None
        or add_permission
        or remove_permission
        or add_user
        or remove_user
        or add_adapter
        or remove_adapter
    ):
        raise typer.BadParameter("give at least one of --name, or an --add or --remove option")
    client = get_state(ctx).client
    current = lookup.group(client, group)

    permission_ids: list[int] | None = None
    if add_permission or remove_permission:
        permissions = lookup.Permissions.fetch(client)
        permission_ids = _changed(
            current.permission_ids,
            add=permissions.ids(add_permission or []),
            remove=dict(zip(remove_permission or [], permissions.ids(remove_permission or []), strict=True)),
            absent=f"{current.name} does not grant {{}}",
            param_hint="--remove-permission",
        )
    user_ids: list[int] | None = None
    if add_user or remove_user:
        user_ids = _changed(
            [user.id for user in current.users],
            add=[lookup.user(client, value).id for value in add_user or []],
            remove={value: lookup.user(client, value).id for value in remove_user or []},
            absent=f"{{}} is not in {current.name}",
            param_hint="--remove-user",
        )
    adapter_ids: list[int] | None = None
    if add_adapter or remove_adapter:
        adapter_ids = _changed(
            [adapter.id for adapter in current.adapters],
            add=[lookup.adapter(client, value).id for value in add_adapter or []],
            remove={value: lookup.adapter(client, value).id for value in remove_adapter or []},
            absent=f"{current.name} does not have the adapter {{}}",
            param_hint="--remove-adapter",
        )
    updated = client.groups.update(
        current.id, name=name, permission_ids=permission_ids, user_ids=user_ids, adapter_ids=adapter_ids
    )
    out.object(record(updated), summary=f"Updated the group {updated.name}")


@app.command(
    "delete",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings groups delete SOC
  octoxlabs settings groups delete SOC Interns --yes

Members lose what the group granted; their accounts stay.
""",
)
def delete_groups(
    ctx: typer.Context,
    groups: Annotated[list[str], typer.Argument(metavar="GROUP", help="The groups' ids or names.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete groups."""
    out = Output.choose(output)
    client = get_state(ctx).client
    found = list({group.id: group for group in (lookup.group(client, value) for value in groups)}.values())
    plural = "s" if len(found) > 1 else ""
    names = ", ".join(group.name for group in found)
    members = sum(group.user_count or 0 for group in found)
    confirm(
        f"Delete the group{plural} {names}{f', with {members} members' if members else ''}?",
        yes=yes,
        action="Deleting groups",
    )
    for group in found:
        client.groups.delete(group.id)
    out.object({"deleted": [group.id for group in found]}, summary=f"Deleted the group{plural} {names}")


@permissions_app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings permissions list
  octoxlabs settings permissions list --search device

Grant one with: octoxlabs settings groups update GROUP --add-permission PERMISSION
""",
)
def list_permissions(
    ctx: typer.Context,
    search: SearchOption = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the permissions groups can grant. The search matches name, codename and app."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    permissions = get_state(ctx).client.permissions
    listing = Listing(lambda page, size: permissions.list(search=search, page=page, size=size), window)
    shown = out.rows((permission_record(permission) for permission in listing), PERMISSION_COLUMNS)
    mention_more(out, listing.total, shown, "permissions", window)


def _changed(
    current: Sequence[int], *, add: Sequence[int], remove: Mapping[str, int], absent: str, param_hint: str
) -> list[int]:
    """The ids of ``current`` without ``remove`` and with ``add``.

    ``remove`` maps the values given on the command line to ids. Removing what is not there is an error, worded by
    ``absent`` with the values in place of ``{}``.
    """
    missing = [value for value, record_id in remove.items() if record_id not in current]
    if missing:
        raise typer.BadParameter(absent.format(", ".join(missing)), param_hint=param_hint)
    kept = [record_id for record_id in current if record_id not in remove.values()]
    return kept + [record_id for record_id in dict.fromkeys(add) if record_id not in kept]
