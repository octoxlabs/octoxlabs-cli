"""Asset owners: ``octoxlabs settings owners`` and ``octoxlabs queries owner``.

A record's ``Owner`` and ``OwnerGroup`` fields hold the email of a user and of a team. Each discovery fills them from
the inventory's source fields, then from the owner rules of saved queries, then from owners picked by hand with an
inventory's ``owner set``: a later step wins.
"""

from __future__ import annotations

from typing import Annotated, Any, cast

import typer
from octoxlabs import UNSET, BadRequestError, OctoxLabs
from octoxlabs.models import AssetOwner, Inventory, OwnerRule, OwnerSource

from octoxlabs_cli import inventories
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.cases import lookup
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

ORDER = (
    "A record's owner comes from its inventory's source fields, then from the rules of saved queries (the rule "
    "higher in the list wins), then from owners picked by hand: a later step wins."
)

settings_app = typer.Typer(
    name="owners",
    help="Where records' owners come from: each inventory's fields, and the owner rules of saved queries.",
    epilog=ORDER + " Pick an owner by hand with an inventory's owner set, such as: octoxlabs devices owner set",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
sources_app = typer.Typer(
    name="sources",
    help="The fields of each inventory's records that Owner and OwnerGroup are copied from on every discovery.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
rules_app = typer.Typer(
    name="rules",
    help="The owner rules of saved queries, in order. Give a query its rule with: octoxlabs queries owner set",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
query_owner_app = typer.Typer(
    name="owner",
    help="The owner and team a saved query gives the records it matches.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
settings_app.add_typer(sources_app)
settings_app.add_typer(rules_app)

SOURCE_COLUMNS = (
    Column("id", "ID"),
    Column("inventory", "Inventory"),
    Column("owner_field", "Owner field"),
    Column("team_field", "Team field"),
)
RULE_COLUMNS = (
    Column("position", "#"),
    Column("id", "ID"),
    Column("query", "Query"),
    Column("inventory", "Inventory"),
    Column("owner", "Owner"),
    Column("team", "Team"),
)

UserOption = Annotated[
    str | None,
    typer.Option(
        "--user",
        metavar="USER",
        show_default=False,
        help="The owner: a username, a user id, me, or none to take it off.",
    ),
]
TeamOption = Annotated[
    str | None,
    typer.Option(
        "--team", metavar="TEAM", show_default=False, help="The team: a name, a team id, or none to take it off."
    ),
]
YesOption = Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")]


def owner_summary(owner: AssetOwner | None) -> dict[str, Any] | None:
    return {"id": owner.id, "name": owner.name, "email": owner.email} if owner else None


def owner_ids(client: OctoxLabs, user: str | None, team: str | None) -> tuple[Any, Any]:
    """The user and team ids options name: ``UNSET`` when not given, ``None`` for ``none``."""
    return (
        lookup.nullable(user, lambda value: lookup.user_id(client, value)),
        lookup.nullable(team, lambda value: lookup.team(client, value).id),
    )


def given(value: Any) -> Any:
    """An id from :func:`owner_ids`, with ``UNSET`` as ``None``."""
    return None if value is UNSET else value


def need_an_owner(owner_id: Any, team_id: Any) -> None:
    """A usage error unless an owner or a team is left: the platform keeps no rule or pick without one."""
    if owner_id in (None, UNSET) and team_id in (None, UNSET):
        raise typer.BadParameter(
            "an owner, a team or both must stay; to take both off, use remove", param_hint="--user"
        )


def _email(owner: AssetOwner | None) -> str:
    return owner.email if owner else ""


# -- Sources --------------------------------------------------------------------------------------------------------


def source_record(source: OwnerSource) -> dict[str, Any]:
    return {
        "id": source.id,
        "inventory": inventories.name_of(source.inventory),
        "owner_field": source.owner_field or None,
        "team_field": source.team_field or None,
    }


InventoryArgument = Annotated[str, typer.Argument(metavar="INVENTORY", help="The inventory, such as devices.")]


def _inventory(value: str) -> Inventory:
    try:
        inventory = inventories.parse(value)
    except typer.BadParameter as error:
        raise typer.BadParameter(error.message, param_hint="INVENTORY") from None
    return cast("Inventory", inventory)


@sources_app.command("list", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings owners sources list\n")
def list_sources(ctx: typer.Context, output: OutputOption = None) -> None:
    """List the inventories that copy owners from their records' fields."""
    out = Output.choose(output)
    out.rows((source_record(source) for source in get_state(ctx).client.owner_sources.list()), SOURCE_COLUMNS)


@sources_app.command(
    "set",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings owners sources set devices --owner-field ManagedBy --team-field Department
  octoxlabs settings owners sources set users --team-field ''     # stop copying the team

The fields are fields of the inventory's records: octoxlabs devices fields lists them. A field's value should be an
email address. The next discovery copies them; octoxlabs settings owners apply does it now.
""",
)
def set_source(
    ctx: typer.Context,
    inventory: InventoryArgument,
    owner_field: Annotated[
        str | None, typer.Option(metavar="FIELD", show_default=False, help="The field the owner is copied from.")
    ] = None,
    team_field: Annotated[
        str | None, typer.Option(metavar="FIELD", show_default=False, help="The field the team is copied from.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Set the fields an inventory's owners are copied from. Only the options given change; '' stops one."""
    out = Output.choose(output)
    if owner_field is None and team_field is None:
        raise typer.BadParameter("give --owner-field, --team-field or both", param_hint="--owner-field")
    chosen = _inventory(inventory)
    try:
        source = get_state(ctx).client.owner_sources.set(chosen, owner_field=owner_field, team_field=team_field)
    except BadRequestError as error:
        raise CLIError(
            str(error),
            exit_code=ExitCode.BAD_REQUEST,
            hint=f"List the fields with: octoxlabs {inventories.name_of(chosen)} fields",
        ) from None
    out.object(
        source_record(source), summary=f"Set where the owners of {inventories.name_of(source.inventory)} come from"
    )


@sources_app.command("delete", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings owners sources delete users\n")
def delete_source(
    ctx: typer.Context, inventory: InventoryArgument, yes: YesOption = False, output: OutputOption = None
) -> None:
    """Stop copying an inventory's owners from its records' fields."""
    out = Output.choose(output)
    sources = get_state(ctx).client.owner_sources
    chosen = _inventory(inventory)
    name = inventories.name_of(chosen)
    source = sources.of(chosen)
    if source is None:
        raise CLIError(f"The {name} copy no owner from their fields", exit_code=ExitCode.NOT_FOUND)
    confirm(f"Stop copying the owners of {name} from their fields?", yes=yes, action="Deleting an owner source")
    sources.delete(source.id)
    out.object({**source_record(source), "deleted": True}, summary=f"The {name} copy no owner from their fields")


# -- Rules ----------------------------------------------------------------------------------------------------------


def rule_record(rule: OwnerRule, position: int | None = None) -> dict[str, Any]:
    return {
        "position": position,
        "id": rule.id,
        "query": rule.query_name or rule.query_id,
        "query_id": rule.query_id,
        "inventory": inventories.name_of(rule.inventory),
        "owner": _email(rule.owner) or None,
        "team": _email(rule.team) or None,
        "owner_user": owner_summary(rule.owner),
        "owner_team": owner_summary(rule.team),
        "created_at": rule.created_at,
    }


RuleArgument = Annotated[
    int, typer.Argument(metavar="ID", help="The rule's id, from: octoxlabs settings owners rules list")
]


@rules_app.command("list", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings owners rules list\n")
def list_rules(ctx: typer.Context, output: OutputOption = None) -> None:
    """List the owner rules in order: when rules match the same record, the one higher in the list wins."""
    out = Output.choose(output)
    rules = get_state(ctx).client.owner_rules.iter()
    out.rows((rule_record(rule, position) for position, rule in enumerate(rules, start=1)), RULE_COLUMNS)


@rules_app.command(
    "move",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings owners rules move 7 --first
  octoxlabs settings owners rules move 7 --after 3
  octoxlabs settings owners rules move 7 --before 3
  octoxlabs settings owners rules move 7 --last
""",
)
def move_rule(
    ctx: typer.Context,
    rule_id: RuleArgument,
    after: Annotated[int | None, typer.Option(metavar="ID", show_default=False, help="Right after this rule.")] = None,
    before: Annotated[
        int | None, typer.Option(metavar="ID", show_default=False, help="Right before this rule.")
    ] = None,
    first: Annotated[bool, typer.Option("--first", help="To the top of the list, where it wins.")] = False,
    last: Annotated[bool, typer.Option("--last", help="To the bottom of the list.")] = False,
    output: OutputOption = None,
) -> None:
    """Move an owner rule up or down the list."""
    out = Output.choose(output)
    if sum((after is not None, before is not None, first, last)) != 1:
        raise typer.BadParameter("give one of --after, --before, --first and --last", param_hint="--after")
    rules = get_state(ctx).client.owner_rules
    if first:
        top = rules.list(size=1).items
        before = top[0].id if top and top[0].id != rule_id else None
        if before is None:
            out.object(rule_record(rules.get(rule_id), 1), summary=f"Rule {rule_id} is first already")
            return
    moved = rules.move(rule_id, after=after, before=before)
    out.object(rule_record(moved), summary=f"Moved rule {rule_id}")


@rules_app.command("delete", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings owners rules delete 7\n")
def delete_rule(
    ctx: typer.Context, rule_id: RuleArgument, yes: YesOption = False, output: OutputOption = None
) -> None:
    """Delete an owner rule. Records keep the owner it gave until the next discovery, or apply."""
    out = Output.choose(output)
    rules = get_state(ctx).client.owner_rules
    rule = rules.get(rule_id)
    confirm(
        f"Delete the owner rule of the query {rule.query_name or rule.query_id}?",
        yes=yes,
        action="Deleting an owner rule",
    )
    rules.delete(rule.id)
    out.object({**rule_record(rule), "deleted": True}, summary=f"Deleted rule {rule.id}")


@settings_app.command(
    "apply",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs settings owners apply\n\n"
    "Without it, the owners change at the next discovery.\n",
)
def apply_owners(ctx: typer.Context, output: OutputOption = None) -> None:
    """Write the owners onto the last discovery now, in the background."""
    out = Output.choose(output)
    message = get_state(ctx).client.owner_rules.apply() or "The owners will be applied in the background."
    out.object({"applying": True, "detail": message}, summary=message)


# -- The rule of a saved query --------------------------------------------------------------------------------------


QueryArgument = Annotated[str, typer.Argument(metavar="QUERY_ID", help="The saved query's id.")]


def _the_rule(client: OctoxLabs, query_id: str) -> OwnerRule:
    rule = client.owner_rules.of(query_id)
    if rule is None:
        raise CLIError(
            f"The query {query_id} gives no owner",
            exit_code=ExitCode.NOT_FOUND,
            hint=f"Give it one with: octoxlabs queries owner set {query_id} --user USER --team TEAM",
        )
    return rule


@query_owner_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs queries owner get 68d3dcf0-d6fd\n")
def get_query_owner(ctx: typer.Context, query_id: QueryArgument, output: OutputOption = None) -> None:
    """Show the owner and team a saved query gives its records."""
    Output.choose(output).object(rule_record(_the_rule(get_state(ctx).client, query_id)))


@query_owner_app.command(
    "set",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs queries owner set 68d3dcf0-d6fd --user ada --team SOC
  octoxlabs queries owner set 68d3dcf0-d6fd --team none     # keep the owner, take the team off

The user and the team need an email address: records get it. A new rule goes last in the list; move it with
octoxlabs settings owners rules move. {ORDER}
""",
)
def set_query_owner(
    ctx: typer.Context, query_id: QueryArgument, user: UserOption = None, team: TeamOption = None,
    output: OutputOption = None,
) -> None:  # fmt: skip
    """Give the records a saved query matches an owner, a team or both."""
    out = Output.choose(output)
    if user is None and team is None:
        raise typer.BadParameter("give --user, --team or both", param_hint="--user")
    client = get_state(ctx).client
    owner_id, team_id = owner_ids(client, user, team)
    current = client.owner_rules.of(query_id)
    if current is None:
        need_an_owner(owner_id, team_id)
        rule = client.owner_rules.create(query_id, owner_id=given(owner_id), team_id=given(team_id))
    else:
        need_an_owner(
            current.owner.id if current.owner and owner_id is UNSET else owner_id,
            current.team.id if current.team and team_id is UNSET else team_id,
        )
        rule = client.owner_rules.update(current.id, owner_id=owner_id, team_id=team_id)
    out.object(rule_record(rule), summary=f"The query {rule.query_name or query_id} gives its records an owner")


@query_owner_app.command(
    "remove", epilog="[bold]Examples[/bold]\n\n  octoxlabs queries owner remove 68d3dcf0-d6fd --yes\n"
)
def remove_query_owner(
    ctx: typer.Context, query_id: QueryArgument, yes: YesOption = False, output: OutputOption = None
) -> None:
    """Delete a saved query's owner rule. Records keep the owner until the next discovery, or apply."""
    out = Output.choose(output)
    client = get_state(ctx).client
    rule = _the_rule(client, query_id)
    confirm(
        f"Delete the owner rule of the query {rule.query_name or query_id}?", yes=yes, action="Deleting an owner rule"
    )
    client.owner_rules.delete(rule.id)
    out.object(
        {**rule_record(rule), "deleted": True}, summary=f"The query {rule.query_name or query_id} gives no owner"
    )
