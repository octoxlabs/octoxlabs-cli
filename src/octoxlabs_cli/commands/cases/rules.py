"""``octoxlabs cases rules``: open cases for a saved query after every discovery. Administrators only."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs
from octoxlabs.models import CaseRule

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.cases import lookup
from octoxlabs_cli.commands.cases.cases import DescriptionFileOption, DescriptionOption, LabelOption, PriorityOption
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.richtext import HtmlOption, rich_text
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="rules",
    help="Rules that open cases for the records of a saved query after every discovery. Administrators only.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

COLUMNS = (
    Column("id", "Id"),
    Column("name", "Name"),
    Column("enabled", "Enabled"),
    Column("mode", "Mode"),
    Column("priority", "Priority"),
    Column("open_case_count", "Open cases"),
    Column("last_run_at", "Last run"),
)
RuleArgument = Annotated[int, typer.Argument(metavar="ID", help="The rule's id.")]
ModeOption = Annotated[
    str | None,
    typer.Option(
        metavar="MODE",
        show_default=False,
        help="single (one case for every match), per-target (one per record) or per-owner (one per owner).",
    ),
]
TitleOption = Annotated[
    str | None,
    typer.Option("--title", "-t", show_default=False, help="The case title; {count} and {query} are filled in."),
]
DueInDaysOption = Annotated[
    str | None,
    typer.Option(metavar="DAYS", show_default=False, help="Each case is due this many days after it opens."),
]


def record(rule: CaseRule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "name": rule.name,
        "enabled": rule.enabled,
        "query_id": rule.query_id,
        "mode": rule.mode.replace("_", "-"),
        "title": rule.title,
        "priority": rule.priority.name.lower(),
        "assignee_id": rule.assignee_id,
        "team_id": rule.team_id,
        "due_in_days": rule.due_in_days,
        "label_ids": rule.label_ids,
        "open_case_count": rule.open_case_count,
        "last_run_at": rule.last_run_at,
        "last_run_result": rule.last_run_result or None,
    }


def _mode(value: str | None) -> Any:
    if value is None:
        return None
    mode = value.replace("-", "_").casefold()
    if mode not in ("single", "per_target", "per_owner"):
        raise typer.BadParameter(f"{value}: the modes are single, per-target and per-owner", param_hint="--mode")
    return mode


def _parse_days(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise typer.BadParameter(f"{text} is not a number of days, or none", param_hint="--due-in-days")
    return int(text)


@app.command(
    "list", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases rules list\n  octoxlabs cases rules list --enabled\n"
)
def list_rules(
    ctx: typer.Context,
    enabled: Annotated[
        bool | None,
        typer.Option("--enabled/--disabled", show_default=False, help="Only enabled, or only disabled, rules."),
    ] = None,
    search: Annotated[str | None, typer.Option("--search", "-s", show_default=False, help="Matches the name.")] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the case rules."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    rules = get_state(ctx).client.case_rules
    listing = Listing(lambda page, size: rules.list(enabled=enabled, search=search, page=page, size=size), window)
    shown = out.rows((record(rule) for rule in listing), COLUMNS)
    mention_more(out, listing.total, shown, "rules", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases rules get 5\n")
def get_rule(ctx: typer.Context, rule_id: RuleArgument, output: OutputOption = None) -> None:
    """Show a case rule."""
    Output.choose(output).object(record(get_state(ctx).client.case_rules.get(rule_id)))


def _assignment(client: OctoxLabs, assignee: str | None, team: str | None) -> dict[str, Any]:
    return {
        "assignee_id": lookup.nullable(assignee, lambda value: lookup.user_id(client, value)),
        "team_id": lookup.nullable(team, lambda value: lookup.team(client, value).id),
    }


@app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs cases rules create "Critical CVEs" -q 68d3dcf0-d6fd -t "{query}: {count} devices" --team SOC
  octoxlabs cases rules create "Unpatched" -q 68d3dcf0-d6fd -t "Patch {query}" --mode per-owner --disabled

A rule opens cases after the next discovery, or when it is run.
""",
)
def create_rule(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(metavar="NAME", help="The rule's name.")],
    query_id: Annotated[
        str,
        typer.Option(
            "--query-id", "-q", metavar="ID", show_default=False, help="A saved query of devices or vulnerabilities."
        ),
    ],
    title: TitleOption = None,
    mode: ModeOption = None,
    assignee: Annotated[str | None, typer.Option(metavar="USER", show_default=False, help="The assignee.")] = None,
    team: Annotated[str | None, typer.Option(metavar="TEAM", show_default=False, help="The team.")] = None,
    priority: PriorityOption = None,
    due_in_days: DueInDaysOption = None,
    label: LabelOption = None,
    description: DescriptionOption = None,
    description_file: DescriptionFileOption = None,
    as_html: HtmlOption = False,
    disabled: Annotated[bool, typer.Option("--disabled", help="Create it disabled.")] = False,
    output: OutputOption = None,
) -> None:
    """Create a case rule."""
    out = Output.choose(output)
    if title is None:
        raise typer.BadParameter("a rule needs the title of its cases", param_hint="--title")
    client = get_state(ctx).client
    query = lookup.saved_query(client, query_id)
    rule = client.case_rules.create(
        name,
        query_id=query.id,
        title=title,
        mode=_mode(mode) or "single",
        description=rich_text(
            description, description_file, as_html=as_html, option="--description", file_option="--description-file"
        ),
        priority=lookup.PRIORITIES[priority.value] if priority is not None else None,
        due_in_days=_parse_days(due_in_days) if due_in_days is not None else None,
        label_ids=lookup.label_ids(client, lookup.split(label)) or None,
        enabled=not disabled,
        assignee_id=lookup.user_id(client, assignee) if assignee is not None else None,
        team_id=lookup.team(client, team).id if team is not None else None,
    )
    out.object(record(rule), summary=f"Created rule {rule.name} ({rule.id})")


@app.command(
    "update",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases rules update 5 --disable\n"
    "  octoxlabs cases rules update 5 --assignee none --team SOC --due-in-days 14\n",
)
def update_rule(
    ctx: typer.Context,
    rule_id: RuleArgument,
    name: Annotated[str | None, typer.Option(show_default=False, help="A new name.")] = None,
    query_id: Annotated[
        str | None, typer.Option("--query-id", "-q", metavar="ID", show_default=False, help="Another saved query.")
    ] = None,
    title: TitleOption = None,
    mode: ModeOption = None,
    assignee: Annotated[
        str | None, typer.Option(metavar="USER", show_default=False, help="The assignee, or none.")
    ] = None,
    team: Annotated[str | None, typer.Option(metavar="TEAM", show_default=False, help="The team, or none.")] = None,
    priority: PriorityOption = None,
    due_in_days: DueInDaysOption = None,
    label: LabelOption = None,
    description: DescriptionOption = None,
    description_file: Annotated[
        Path | None,
        typer.Option("--description-file", metavar="FILE", show_default=False, help="Read it from a file; - stdin."),
    ] = None,
    as_html: HtmlOption = False,
    enabled: Annotated[
        bool | None, typer.Option("--enable/--disable", show_default=False, help="Turn the rule on or off.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change a case rule. Only the options given change; --label replaces the labels."""
    out = Output.choose(output)
    body = rich_text(
        description, description_file, as_html=as_html, option="--description", file_option="--description-file"
    )
    given = (name, query_id, title, mode, assignee, team, priority, due_in_days, label, body, enabled)
    if all(value is None for value in given):
        raise typer.BadParameter("give at least one option to change")
    client = get_state(ctx).client
    rule = client.case_rules.update(
        rule_id,
        name=name,
        query_id=lookup.saved_query(client, query_id).id if query_id is not None else None,
        title=title,
        mode=_mode(mode),
        description=body,
        priority=lookup.PRIORITIES[priority.value] if priority is not None else None,
        due_in_days=lookup.nullable(due_in_days, _parse_days),
        label_ids=lookup.label_ids(client, lookup.split(label)) if label is not None else None,
        enabled=enabled,
        **_assignment(client, assignee, team),
    )
    out.object(record(rule), summary=f"Updated rule {rule.name}")


@app.command("delete", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases rules delete 5 --yes\n")
def delete_rule(
    ctx: typer.Context,
    rule_id: RuleArgument,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete a case rule. The cases it opened stay."""
    out = Output.choose(output)
    rules = get_state(ctx).client.case_rules
    rule = rules.get(rule_id)
    confirm(f"Delete the rule {rule.name}?", yes=yes, action="Deleting a rule")
    rules.delete(rule_id)
    out.object({"deleted": rule_id, "name": rule.name}, summary=f"Deleted rule {rule.name}")


@app.command("run", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases rules run 5\n")
def run_rule(ctx: typer.Context, rule_id: RuleArgument, output: OutputOption = None) -> None:
    """Run a case rule now, in the background: it opens cases for matches no open case of the rule holds."""
    out = Output.choose(output)
    get_state(ctx).client.case_rules.run(rule_id)
    out.object({"rule": rule_id, "queued": True}, summary=f"Rule {rule_id} is running in the background")
    out.message(f"See its result with: octoxlabs cases rules get {rule_id}")
