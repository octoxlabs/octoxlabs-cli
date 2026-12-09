"""``octoxlabs cases``: list, open, change and close cases.

A case is named by its key, such as ``OCM-12``, or its id. Cases track device and vulnerability records: a
vulnerability case tracks the devices the vulnerabilities are on, one item per vulnerability and device.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import NotFoundError, OctoxLabs, WaitTimeoutError
from octoxlabs.models import Case, CaseHistoryEntry, CaseTargets, Inventory
from octoxlabs.resources.cases import parse_case_id

from octoxlabs_cli.commands._options import IntervalOption, OutputOption, WaitTimeoutOption
from octoxlabs_cli.commands.cases import lookup
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.richtext import HtmlOption, rich_text, to_text
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="cases",
    help="Cases: tracked work on device and vulnerability records, assigned to a user or a team.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

COLUMNS = (
    Column("key", "Key"),
    Column("title", "Title"),
    Column("status", "Status"),
    Column("priority", "Priority"),
    Column("assignee", "Assignee"),
    Column("team", "Team"),
    Column("due_date", "Due"),
    Column("progress", "Resolved"),
)
HISTORY_COLUMNS = (
    Column("created_at", "When"),
    Column("user", "By"),
    Column("field", "Field"),
    Column("old_value", "From"),
    Column("new_value", "To"),
)


class Priority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Status(StrEnum):
    BACKLOG = "backlog"
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    VERIFICATION = "verification"
    DONE = "done"
    CANCELLED = "cancelled"


class SourceInventory(StrEnum):
    DEVICES = "devices"
    VULNERABILITIES = "vulnerabilities"

    @property
    def inventory(self) -> Inventory:
        return Inventory.DEVICE if self is SourceInventory.DEVICES else Inventory.VULNERABILITY


def _check_case(value: str) -> str:
    try:
        parse_case_id(value)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from None
    return value


def _check_cases(values: list[str]) -> list[str]:
    return [_check_case(value) for value in values]


CaseArgument = Annotated[
    str,
    typer.Argument(metavar="CASE", callback=_check_case, help="The case's key, such as OCM-12, or its id."),
]
CasesArgument = Annotated[
    list[str],
    typer.Argument(metavar="CASE", callback=_check_cases, help="The cases' keys, such as OCM-12, or ids."),
]
TitleOption = Annotated[str | None, typer.Option("--title", "-t", show_default=False, help="The case's title.")]
PriorityOption = Annotated[
    Priority | None, typer.Option(case_sensitive=False, show_default=False, help="low, medium, high or critical.")
]
StatusOption = Annotated[
    Status | None,
    typer.Option(
        case_sensitive=False,
        show_default=False,
        help="backlog, todo, in_progress, verification, done or cancelled.",
    ),
]
DescriptionOption = Annotated[
    str | None, typer.Option(show_default=False, help="The description, as plain text unless --html.")
]
DescriptionFileOption = Annotated[
    Path | None,
    typer.Option(
        "--description-file",
        metavar="FILE",
        show_default=False,
        help="Read the description from this file; - reads standard input.",
    ),
]
LabelOption = Annotated[
    list[str] | None,
    typer.Option("--label", "-l", metavar="LABEL", show_default=False, help="A label's name or id. Repeat it."),
]

SOURCE_OPTIONS = "--devices, --vulnerabilities, --query or --query-id"
SOURCE_HELP = """
A case is assigned to a user, a team, or both, and the user must be a member or the lead of the team; --per-owner
assigns each case to the owner of its records instead. A vulnerability case tracks the devices the vulnerabilities are
on, one item per vulnerability and device; --dry-run counts them. Selections of more than 500 items or 20 cases are
created in the background, and the command waits for them unless --no-wait.
"""


def record(case: Case, *, text: bool = False) -> dict[str, Any]:
    """A case as the commands show it; ``text`` shows the description without its HTML."""
    return {
        "id": case.id,
        "key": case.key,
        "title": case.title,
        "status": case.status.value,
        "priority": case.priority.name.lower(),
        "assignee": case.assignee.name if case.assignee else None,
        "team": case.team.name if case.team else None,
        "due_date": case.due_date,
        "labels": [label.name for label in case.labels],
        "progress": f"{case.resolved_items}/{case.total_items}" if case.total_items else None,
        "resolved_items": case.resolved_items,
        "total_items": case.total_items,
        "asset_count": case.asset_count,
        "description": to_text(case.description) if text else case.description,
        "related_cases": [related.name for related in case.related_cases],
        "rule": case.rule.name if case.rule else None,
        "external_issue": case.external_issue_key,
        "created_by": case.created_by.name if case.created_by else None,
        "created_at": case.created_at,
        "updated_at": case.updated_at,
    }


def show_cases(out: Output, cases: Iterable[Case]) -> int:
    return out.rows((record(case) for case in cases), COLUMNS)


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise typer.BadParameter(f"{value} is not a date such as 2027-01-31", param_hint="--due") from None


# -- Listing and reading --------------------------------------------------------------------------------------------


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs cases list
  octoxlabs cases list --mine --open
  octoxlabs cases list --status todo,in_progress --priority high,critical
  octoxlabs cases list --team SOC --label prod -s "web servers"
  octoxlabs cases list --assignee none --all -o jsonl
""",
)
def list_cases(
    ctx: typer.Context,
    status: Annotated[
        list[str] | None,
        typer.Option(metavar="STATUS", show_default=False, help="Only cases with these statuses; comma-separated."),
    ] = None,
    priority: Annotated[
        list[str] | None,
        typer.Option(metavar="PRIORITY", show_default=False, help="Only cases with these priorities."),
    ] = None,
    assignee: Annotated[
        list[str] | None,
        typer.Option(
            metavar="USER", show_default=False, help="Only cases assigned to these users: usernames, me or none."
        ),
    ] = None,
    mine: Annotated[bool, typer.Option("--mine", help="Only cases assigned to you.")] = False,
    team: Annotated[
        list[str] | None, typer.Option(metavar="TEAM", show_default=False, help="Only cases of these teams.")
    ] = None,
    label: LabelOption = None,
    is_open: Annotated[
        bool | None,
        typer.Option("--open/--closed", show_default=False, help="Only open cases, or only done and cancelled ones."),
    ] = None,
    search: Annotated[
        str | None,
        typer.Option("--search", "-s", show_default=False, help="Matches the title, the description and the key."),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the cases you can see, newest first."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client
    statuses = lookup.split(status)
    if unknown := [value for value in statuses if value not in lookup.STATUSES]:
        raise typer.BadParameter(
            f"{', '.join(unknown)}: the statuses are {', '.join(lookup.STATUSES)}", param_hint="--status"
        )
    priorities = lookup.split(priority)
    if unknown := [value for value in priorities if value.casefold() not in lookup.PRIORITIES]:
        raise typer.BadParameter(
            f"{', '.join(unknown)}: the priorities are {', '.join(lookup.PRIORITIES)}", param_hint="--priority"
        )
    assignees = lookup.split(assignee)
    filters: dict[str, Any] = {
        "status": statuses or None,
        "priority": [lookup.PRIORITIES[value.casefold()] for value in priorities] or None,
        "assignee_ids": [lookup.user_id(client, value) for value in assignees if value.casefold() != lookup.NONE]
        or None,
        "unassigned": any(value.casefold() == lookup.NONE for value in assignees),
        "mine": mine,
        "team_ids": [lookup.team(client, value).id for value in lookup.split(team)] or None,
        "label_ids": lookup.label_ids(client, lookup.split(label)) or None,
        "is_open": is_open,
        "search": search,
    }
    listing = Listing(lambda page, size: client.cases.list(page=page, size=size, **filters), window)
    shown = show_cases(out, listing)
    mention_more(out, listing.total, shown, "cases", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases get OCM-12\n  octoxlabs cases get 12 -o json\n")
def get_case(ctx: typer.Context, case: CaseArgument, output: OutputOption = None) -> None:
    """Show a case, with its description and related cases."""
    out = Output.choose(output)
    out.object(record(get_state(ctx).client.cases.get(case), text=out.format is OutputFormat.TABLE))


@app.command(
    "counts",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases counts\n  octoxlabs cases counts --mine\n"
    "  octoxlabs cases counts --team SOC\n",
)
def count_cases(
    ctx: typer.Context,
    mine: Annotated[bool, typer.Option("--mine", help="Only cases assigned to you.")] = False,
    team: Annotated[
        list[str] | None, typer.Option(metavar="TEAM", show_default=False, help="Only cases of these teams.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Count the cases you can see, per status."""
    out = Output.choose(output)
    client = get_state(ctx).client
    team_ids = [lookup.team(client, value).id for value in lookup.split(team)] or None
    counts = client.cases.counts(mine=mine, team_ids=team_ids)
    out.object({status.value: count for status, count in counts.items()})


@app.command(
    "history",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases history OCM-12\n"
    "  octoxlabs cases history OCM-12 --all -o json\n",
)
def case_history(
    ctx: typer.Context,
    case: CaseArgument,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """Show the changes to a case, newest first."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    cases = get_state(ctx).client.cases
    listing = Listing(lambda page, size: cases.history(case, page=page, size=size), window)
    shown = out.rows(
        (history_record(entry, text=out.format is OutputFormat.TABLE) for entry in listing), HISTORY_COLUMNS
    )
    mention_more(out, listing.total, shown, "changes", window)


def history_record(entry: CaseHistoryEntry, *, text: bool) -> dict[str, Any]:
    return {
        "created_at": entry.created_at,
        "user": entry.user.name if entry.user else entry.origin,
        "origin": entry.origin,
        "field": entry.field,
        "old_value": _change(entry.old_value) if text else entry.old_value,
        "new_value": _change(entry.new_value) if text else entry.new_value,
    }


def _change(value: Any) -> Any:
    """A history value in a table: users, teams and labels by name, and records in short."""
    if isinstance(value, list):
        return ", ".join(str(_change(item)) for item in value)
    if isinstance(value, dict):
        for key in ("username", "name", "key"):
            if key in value:
                return value[key]
        return ", ".join(f"{key}: {_change(item)}" for key, item in value.items())
    return value


# -- Creating -------------------------------------------------------------------------------------------------------


@app.command(
    "create",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs cases create -t "Patch web servers" --team SOC --devices web-01,web-02
  octoxlabs cases create -t "Critical CVEs" --assignee me --vulnerabilities CVE-2024-3094,PT-12
  octoxlabs cases create -t "Linux servers" --team SOC --query 'OS.Type = Linux' --per-target
  octoxlabs cases create -t "From a saved query" --team SOC --query-id 68d3dcf0-d6fd --dry-run
  octoxlabs devices search 'OS.Type = Windows' -f Hostname -o jsonl \\
      | octoxlabs cases create -t "Windows" --team SOC --devices -
{SOURCE_HELP}""",
)
def create_case(
    ctx: typer.Context,
    title: TitleOption = None,
    assignee: Annotated[
        str | None, typer.Option(metavar="USER", show_default=False, help="The assignee's username, or me.")
    ] = None,
    team: Annotated[str | None, typer.Option(metavar="TEAM", show_default=False, help="The team's name.")] = None,
    priority: PriorityOption = None,
    status: StatusOption = None,
    due: Annotated[
        str | None, typer.Option(metavar="DATE", show_default=False, help="The due date, such as 2027-01-31.")
    ] = None,
    label: LabelOption = None,
    description: DescriptionOption = None,
    description_file: DescriptionFileOption = None,
    as_html: HtmlOption = False,
    devices: Annotated[
        list[str] | None,
        typer.Option(
            metavar="HOSTNAME",
            show_default=False,
            help="Devices to track by hostname; comma-separated, or - to read them from standard input.",
        ),
    ] = None,
    vulnerabilities: Annotated[
        list[str] | None,
        typer.Option(
            metavar="ID",
            show_default=False,
            help="Vulnerabilities whose devices to track: CVE ids or pentest findings' PT- ids; - reads them from "
            "standard input.",
        ),
    ] = None,
    query: Annotated[
        str | None, typer.Option(show_default=False, help="Track the records that match this query.")
    ] = None,
    inventory: Annotated[
        SourceInventory,
        typer.Option(case_sensitive=False, help="The inventory --query searches: devices or vulnerabilities."),
    ] = SourceInventory.DEVICES,
    query_id: Annotated[
        str | None,
        typer.Option(
            "--query-id", "-q", metavar="ID", show_default=False, help="Track the records of this saved query."
        ),
    ] = None,
    per_target: Annotated[bool, typer.Option("--per-target", help="One case per record (at most 500).")] = False,
    per_owner: Annotated[
        bool, typer.Option("--per-owner", help="One case per owner of the records, assigned to that owner.")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Count the records the cases would track, and create nothing.")
    ] = False,
    no_wait: Annotated[
        bool, typer.Option("--no-wait", help="Print the job id of a background creation instead of waiting.")
    ] = False,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Open cases, for devices, vulnerabilities or none."""
    out = Output.choose(output)
    client = get_state(ctx).client
    if sum(value is not None for value in (devices, vulnerabilities, query, query_id)) > 1:
        raise typer.BadParameter(f"give only one of {SOURCE_OPTIONS}")
    if per_target and per_owner:
        raise typer.BadParameter("give either --per-target or --per-owner, not both")
    text = rich_text(
        description, description_file, as_html=as_html, option="--description", file_option="--description-file"
    )
    source = _source(client, devices, vulnerabilities, query, inventory, query_id)
    if dry_run:
        if source is None:
            raise typer.BadParameter(f"--dry-run counts records: give {SOURCE_OPTIONS}")
        _show_targets(out, client.cases.preview(**source), source["inventory"])
        return
    if title is None:
        raise typer.BadParameter("a case needs a title", param_hint="--title")
    mode = "per_target" if per_target else "per_owner" if per_owner else "single"
    if mode != "single" and source is None:
        raise typer.BadParameter(f"--{mode.replace('_', '-')} needs records: give {SOURCE_OPTIONS}")
    if assignee is None and team is None and mode != "per_owner":
        raise typer.BadParameter("a case needs --assignee, --team or both")
    created = client.cases.create(
        title,
        assignee_id=lookup.user_id(client, assignee) if assignee is not None else None,
        team_id=lookup.team(client, team).id if team is not None else None,
        description=text,
        status=status.value if status is not None else None,
        priority=lookup.PRIORITIES[priority.value] if priority is not None else None,
        due_date=_parse_date(due) if due is not None else None,
        label_ids=lookup.label_ids(client, lookup.split(label)) or None,
        mode=mode,  # type: ignore[arg-type]
        **(source or {}),
    )
    if created.job_id is None:
        _show_created(out, created.cases)
        return
    if no_wait:
        out.object({"job_id": created.job_id}, summary=f"Creating the cases in the background: job {created.job_id}")
        out.message(f"Wait for them with: octoxlabs cases job {created.job_id} --wait")
        return
    _wait_for_job(out, client, created.job_id, interval=2, timeout=wait_timeout)


def _source(
    client: OctoxLabs,
    devices: list[str] | None,
    vulnerabilities: list[str] | None,
    query: str | None,
    inventory: SourceInventory,
    query_id: str | None,
) -> dict[str, Any] | None:
    if devices is not None:
        return {"inventory": Inventory.DEVICE, "asset_ids": lookup.record_ids(devices, Inventory.DEVICE)}
    if vulnerabilities is not None:
        return {
            "inventory": Inventory.VULNERABILITY,
            "asset_ids": lookup.record_ids(vulnerabilities, Inventory.VULNERABILITY),
        }
    if query is not None:
        return {"inventory": inventory.inventory, "query": query}
    if query_id is not None:
        saved = lookup.saved_query(client, query_id)
        return {"inventory": saved.inventory, "query_id": saved.id}
    return None


def _show_targets(out: Output, targets: CaseTargets, inventory: Inventory) -> None:
    if inventory is Inventory.VULNERABILITY:
        summary = (
            f"{targets.source_count} vulnerabilities → {targets.item_count} items on {targets.target_count} devices"
        )
    else:
        summary = f"{targets.target_count} devices"
    if targets.item_count == 0:
        summary += ": no records to track"
    out.object(
        {
            "source_count": targets.source_count,
            "item_count": targets.item_count,
            "target_count": targets.target_count,
            "sample": targets.sample,
        },
        summary=summary,
    )


def _show_created(out: Output, cases: list[Case]) -> None:
    if len(cases) == 1 and out.format is OutputFormat.TABLE:
        out.object(record(cases[0]), summary=f"Created {cases[0].key}: {cases[0].title}")
        return
    show_cases(out, cases)
    if out.format is OutputFormat.TABLE:
        out.message(f"Created {len(cases)} cases")


def _wait_for_job(out: Output, client: OctoxLabs, job_id: str, *, interval: float, timeout: float | None) -> None:
    with out.progress("Creating the cases") as progress:
        try:
            job = client.cases.wait_for_job(
                job_id,
                interval=interval,
                timeout=timeout,
                on_update=lambda current: progress.update(f"Creating the cases: {current.status}"),
            )
        except WaitTimeoutError as error:
            raise CLIError(
                str(error),
                exit_code=ExitCode.WAIT_TIMEOUT,
                hint=f"It goes on on the server. Wait again with: octoxlabs cases job {job_id} --wait",
            ) from error
    if job.status != "completed":
        raise CLIError(
            f"Creating the cases failed{': ' + job.detail if job.detail else ''}", exit_code=ExitCode.JOB_FAILED
        )
    _show_created(out, list(client.cases.iter(keys=job.case_ids)) if job.case_ids else [])


@app.command(
    "job",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases job 3f2a9c…\n  octoxlabs cases job 3f2a9c… --wait\n",
)
def case_job(
    ctx: typer.Context,
    job_id: Annotated[str, typer.Argument(metavar="JOB", help="The job id cases create --no-wait printed.")],
    wait: Annotated[
        bool, typer.Option("--wait", help="Wait for it to end and show the cases; exit code 11 when it failed.")
    ] = False,
    interval: IntervalOption = 2,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Show a background case creation."""
    out = Output.choose(output)
    client = get_state(ctx).client
    if wait:
        _wait_for_job(out, client, job_id, interval=interval, timeout=wait_timeout)
        return
    try:
        job = client.cases.job(job_id)
    except NotFoundError:
        raise CLIError(
            f"No case job has the id {job_id}",
            exit_code=ExitCode.NOT_FOUND,
            hint="The server keeps a job for a while after it ends; find its cases with: octoxlabs cases list",
        ) from None
    out.object({"job_id": job.id, "status": job.status, "case_ids": job.case_ids, "detail": job.detail or None})


# -- Changing -------------------------------------------------------------------------------------------------------


@app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs cases update OCM-12 --status in_progress
  octoxlabs cases update OCM-12 --assignee ali --priority critical --due 2027-01-31
  octoxlabs cases update OCM-12 --add-label prod --remove-label triage
  octoxlabs cases update OCM-12 --assignee none --team SOC
  octoxlabs cases update OCM-12 --description-file notes.md

Moving a case to done resolves its open items.
""",
)
def update_case(
    ctx: typer.Context,
    case: CaseArgument,
    title: TitleOption = None,
    status: StatusOption = None,
    priority: PriorityOption = None,
    assignee: Annotated[
        str | None,
        typer.Option(metavar="USER", show_default=False, help="The assignee's username, me, or none to unassign."),
    ] = None,
    team: Annotated[
        str | None, typer.Option(metavar="TEAM", show_default=False, help="The team's name, or none.")
    ] = None,
    due: Annotated[
        str | None, typer.Option(metavar="DATE", show_default=False, help="The due date, or none to clear it.")
    ] = None,
    add_label: Annotated[
        list[str] | None, typer.Option(metavar="LABEL", show_default=False, help="A label to add. Repeat it.")
    ] = None,
    remove_label: Annotated[
        list[str] | None, typer.Option(metavar="LABEL", show_default=False, help="A label to remove. Repeat it.")
    ] = None,
    description: DescriptionOption = None,
    description_file: DescriptionFileOption = None,
    as_html: HtmlOption = False,
    output: OutputOption = None,
) -> None:
    """Change a case. Only the options given change."""
    out = Output.choose(output)
    client = get_state(ctx).client
    body = rich_text(
        description, description_file, as_html=as_html, option="--description", file_option="--description-file"
    )
    given = (title, status, priority, assignee, team, due, add_label, remove_label, body)
    if all(value is None for value in given):
        raise typer.BadParameter("give at least one option to change")
    label_ids = None
    if add_label or remove_label:
        current = {label.id for label in client.cases.get(case).labels}
        adding = lookup.label_ids(client, lookup.split(add_label))
        removing = set(lookup.label_ids(client, lookup.split(remove_label)))
        label_ids = [label_id for label_id in [*sorted(current), *adding] if label_id not in removing]
    updated = client.cases.update(
        case,
        title=title,
        description=body,
        status=status.value if status is not None else None,
        priority=lookup.PRIORITIES[priority.value] if priority is not None else None,
        assignee_id=lookup.nullable(assignee, lambda value: lookup.user_id(client, value)),
        team_id=lookup.nullable(team, lambda value: lookup.team(client, value).id),
        due_date=lookup.nullable(due, _parse_date),
        label_ids=list(dict.fromkeys(label_ids)) if label_ids is not None else None,
    )
    out.object(record(updated), summary=f"Updated {updated.key}: {updated.status.value}")


@app.command(
    "delete",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases delete OCM-12\n  octoxlabs cases delete OCM-12 OCM-13 --yes\n\n"
    "To close a case instead: octoxlabs cases update OCM-12 --status cancelled\n",
)
def delete_cases(
    ctx: typer.Context,
    cases: CasesArgument,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete cases."""
    out = Output.choose(output)
    client = get_state(ctx).client
    found = [client.cases.get(case_id) for case_id in dict.fromkeys(parse_case_id(case) for case in cases)]
    described = "; ".join(f"{case.key} ({case.title})" for case in found)
    plural = "s" if len(found) > 1 else ""
    confirm(f"Delete the case{plural} {described}?", yes=yes, action="Deleting cases")
    for case in found:
        client.cases.delete(case.id)
    keys = [case.key for case in found]
    out.object({"deleted": keys}, summary=f"Deleted {', '.join(keys)}")


@app.command(
    "split",
    epilog="""[bold]Examples[/bold]

  octoxlabs cases split OCM-12 --assignee ali --item web-01 --item web-02
  octoxlabs cases split OCM-12 --assignee ali --query 'Hostname = db*'

The new case keeps the team, and its assignee must be a member or the lead of the team. A done or cancelled case
cannot be split, and at least one item stays.
""",
)
def split_case(
    ctx: typer.Context,
    case: CaseArgument,
    assignee: Annotated[
        str, typer.Option(metavar="USER", help="The new case's assignee: a username, or me.", show_default=False)
    ],
    item: Annotated[
        list[str] | None,
        typer.Option(
            metavar="ITEM", show_default=False, help="An item to move: its id, or the record it tracks. Repeat it."
        ),
    ] = None,
    query: Annotated[
        str | None, typer.Option(show_default=False, help="Move the items whose records match this query.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Move items of a case to a new case."""
    out = Output.choose(output)
    if (item is None) == (query is None):
        raise typer.BadParameter("give either --item or --query")
    client = get_state(ctx).client
    kept, created = client.cases.split(
        case,
        assignee_id=lookup.user_id(client, assignee),
        item_ids=lookup.item_ids(client, case, item) if item is not None else None,
        query=query,
    )
    show_cases(out, [kept, created])
    if out.format is OutputFormat.TABLE:
        out.message(f"Moved {created.total_items} items of {kept.key} to {created.key}")
