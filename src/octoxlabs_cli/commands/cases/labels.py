"""``octoxlabs cases labels`` and ``octoxlabs cases teams``: what cases are sorted by and assigned to."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from octoxlabs.models import CaseLabel, Team

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.cases import lookup
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

labels_app = typer.Typer(
    name="labels",
    help="Labels put on cases. Changing them takes administrator rights.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
teams_app = typer.Typer(
    name="teams",
    help="Teams cases are assigned to. Teams form a tree: a lead sees the cases of every team below.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

LABEL_COLUMNS = (Column("id", "Id"), Column("name", "Name"), Column("color", "Color"), Column("case_count", "Cases"))
TEAM_COLUMNS = (
    Column("id", "Id"),
    Column("name", "Name"),
    Column("lead", "Lead"),
    Column("member_count", "Members"),
    Column("parent", "Parent"),
    Column("email", "Email"),
)
LabelArgument = Annotated[str, typer.Argument(metavar="LABEL", help="The label's name or id.")]
TeamArgument = Annotated[str, typer.Argument(metavar="TEAM", help="The team's name or id.")]
SearchOption = Annotated[str | None, typer.Option("--search", "-s", show_default=False, help="Matches the name.")]
YesOption = Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")]


def label_record(label: CaseLabel) -> dict[str, Any]:
    return {"id": label.id, "name": label.name, "color": label.color, "case_count": label.case_count}


def _label(ctx: typer.Context, value: str) -> CaseLabel:
    client = get_state(ctx).client
    return client.case_labels.get(lookup.label_ids(client, [value])[0])


@labels_app.command(
    "list", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases labels list\n  octoxlabs cases labels list -s prod\n"
)
def list_labels(
    ctx: typer.Context,
    search: SearchOption = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the labels, with how many cases carry each."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    labels = get_state(ctx).client.case_labels
    listing = Listing(lambda page, size: labels.list(search=search, page=page, size=size), window)
    shown = out.rows((label_record(label) for label in listing), LABEL_COLUMNS)
    mention_more(out, listing.total, shown, "labels", window)


ColorOption = Annotated[
    str | None, typer.Option(metavar="HEX", show_default=False, help="A hex color, such as #EF4444.")
]


@labels_app.command(
    "create",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases labels create prod\n"
    "  octoxlabs cases labels create urgent --color '#EF4444'\n",
)
def create_label(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(metavar="NAME", help="The label's name; names are unique.")],
    color: ColorOption = None,
    output: OutputOption = None,
) -> None:
    """Create a label."""
    out = Output.choose(output)
    label = get_state(ctx).client.case_labels.create(name, color=color)
    out.object(label_record(label), summary=f"Created label {label.name} ({label.id})")


@labels_app.command(
    "update", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases labels update prod --name production\n"
)
def update_label(
    ctx: typer.Context,
    label: LabelArgument,
    name: Annotated[str | None, typer.Option(show_default=False, help="A new name.")] = None,
    color: ColorOption = None,
    output: OutputOption = None,
) -> None:
    """Rename or recolor a label."""
    out = Output.choose(output)
    if name is None and color is None:
        raise typer.BadParameter("give --name, --color or both")
    found = _label(ctx, label)
    updated = get_state(ctx).client.case_labels.update(found.id, name=name, color=color)
    out.object(label_record(updated), summary=f"Updated label {updated.name}")


@labels_app.command("delete", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases labels delete triage --yes\n")
def delete_label(
    ctx: typer.Context, label: LabelArgument, yes: YesOption = False, output: OutputOption = None
) -> None:
    """Delete a label. The cases that carry it lose it and keep everything else."""
    out = Output.choose(output)
    found = _label(ctx, label)
    confirm(f"Delete the label {found.name}?", yes=yes, action="Deleting a label")
    get_state(ctx).client.case_labels.delete(found.id)
    out.object({"deleted": found.id, "name": found.name}, summary=f"Deleted label {found.name}")


# -- Teams ----------------------------------------------------------------------------------------------------------


def team_record(team: Team, *, parents: dict[int, str] | None = None) -> dict[str, Any]:
    return {
        "id": team.id,
        "name": team.name,
        "email": team.email or None,
        "parent": (parents or {}).get(team.parent_id, team.parent_id) if team.parent_id else None,
        "lead": team.lead.name if team.lead else None,
        "members": [member.name for member in team.members],
        "member_count": team.member_count,
    }


@teams_app.command(
    "list", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases teams list\n  octoxlabs cases teams list -s soc\n"
)
def list_teams(
    ctx: typer.Context,
    search: SearchOption = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the teams."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    teams = get_state(ctx).client.teams
    listing = Listing(lambda page, size: teams.list(search=search, page=page, size=size), window)
    shown = out.rows((team_record(team) for team in listing), TEAM_COLUMNS)
    mention_more(out, listing.total, shown, "teams", window)


@teams_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases teams get SOC\n")
def get_team(ctx: typer.Context, team: TeamArgument, output: OutputOption = None) -> None:
    """Show a team with its lead and members."""
    out = Output.choose(output)
    client = get_state(ctx).client
    found = lookup.team(client, team)
    parents = {found.parent_id: client.teams.get(found.parent_id).name} if found.parent_id else None
    out.object(team_record(found, parents=parents))


EmailOption = Annotated[
    str | None,
    typer.Option(show_default=False, help="The team's address; the owner of records it owns maps to the team."),
]


@teams_app.command(
    "create",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases teams create SOC --lead ayse --member ali --member veli\n"
    "  octoxlabs cases teams create 'SOC Tier 2' --parent SOC --email soc2@example.com\n",
)
def create_team(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(metavar="NAME", help="The team's name.")],
    email: EmailOption = None,
    parent: Annotated[str | None, typer.Option(metavar="TEAM", show_default=False, help="The team above it.")] = None,
    lead: Annotated[str | None, typer.Option(metavar="USER", show_default=False, help="Who leads it.")] = None,
    member: Annotated[
        list[str] | None, typer.Option(metavar="USER", show_default=False, help="A member's username. Repeat it.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Create a team."""
    out = Output.choose(output)
    client = get_state(ctx).client
    team = client.teams.create(
        name,
        email=email,
        parent_id=lookup.team(client, parent).id if parent is not None else None,
        lead_id=lookup.user_id(client, lead) if lead is not None else None,
        member_ids=[lookup.user_id(client, value) for value in lookup.split(member)] or None,
    )
    out.object(team_record(team), summary=f"Created team {team.name} ({team.id})")


@teams_app.command(
    "update",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases teams update SOC --add-member ali --remove-member veli\n"
    "  octoxlabs cases teams update SOC --lead ayse --parent none\n",
)
def update_team(
    ctx: typer.Context,
    team: TeamArgument,
    name: Annotated[str | None, typer.Option(show_default=False, help="A new name.")] = None,
    email: EmailOption = None,
    parent: Annotated[
        str | None, typer.Option(metavar="TEAM", show_default=False, help="The team above it, or none.")
    ] = None,
    lead: Annotated[
        str | None, typer.Option(metavar="USER", show_default=False, help="Who leads it, or none.")
    ] = None,
    add_member: Annotated[
        list[str] | None, typer.Option(metavar="USER", show_default=False, help="A member to add. Repeat it.")
    ] = None,
    remove_member: Annotated[
        list[str] | None, typer.Option(metavar="USER", show_default=False, help="A member to remove. Repeat it.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change a team. Only the options given change."""
    out = Output.choose(output)
    if all(value is None for value in (name, email, parent, lead, add_member, remove_member)):
        raise typer.BadParameter("give at least one option to change")
    client = get_state(ctx).client
    found = lookup.team(client, team)
    member_ids = None
    if add_member or remove_member:
        current = [member.id for member in found.members]
        removing = {lookup.user_id(client, value) for value in lookup.split(remove_member)}
        if missing := removing.difference(current):
            raise CLIError(
                f"{len(missing)} of the users to remove are not members of {found.name}",
                exit_code=ExitCode.USAGE,
                hint=f"See the members with: octoxlabs cases teams get {found.name}",
            )
        adding = [lookup.user_id(client, value) for value in lookup.split(add_member)]
        member_ids = [user for user in dict.fromkeys([*current, *adding]) if user not in removing]
    updated = client.teams.update(
        found.id,
        name=name,
        email=email,
        parent_id=lookup.nullable(parent, lambda value: lookup.team(client, value).id),
        lead_id=lookup.nullable(lead, lambda value: lookup.user_id(client, value)),
        member_ids=member_ids,
    )
    out.object(team_record(updated), summary=f"Updated team {updated.name}")


@teams_app.command("delete", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases teams delete 'SOC Tier 2' --yes\n")
def delete_team(ctx: typer.Context, team: TeamArgument, yes: YesOption = False, output: OutputOption = None) -> None:
    """Delete a team. A team with sub-teams or open cases cannot be deleted."""
    out = Output.choose(output)
    client = get_state(ctx).client
    found = lookup.team(client, team)
    confirm(f"Delete the team {found.name}?", yes=yes, action="Deleting a team")
    client.teams.delete(found.id)
    out.object({"deleted": found.id, "name": found.name}, summary=f"Deleted team {found.name}")
