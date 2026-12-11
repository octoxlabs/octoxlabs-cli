"""``octoxlabs activities``: what users did, and the platform's system logs."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs
from octoxlabs.models import Activity, ActivityLevel, SystemLog

from octoxlabs_cli import prompts
from octoxlabs_cli.commands._options import OutputOption, SinceOption, UntilOption, moment_range
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="activities",
    help="Activities: what users did, such as signing in or changing records, and the platform's system logs.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
system_app = typer.Typer(
    name="system",
    help="System logs: what the platform's services logged, such as the steps of discoveries and adapters.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(system_app)


class Level(StrEnum):
    SUCCESS = "success"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class LogLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


COLUMNS = (
    Column("id", "ID"),
    Column("timestamp", "Time"),
    Column("level", "Level"),
    Column("verb", "Verb"),
    Column("text", "Activity"),
    Column("ip_address", "Address"),
)
LOG_COLUMNS = (
    Column("date", "Time"),
    Column("level", "Level"),
    Column("source", "Source"),
    Column("discovery_id", "Discovery"),
    Column("module", "Module"),
    Column("message", "Message"),
)


def record(activity: Activity) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": activity.id,
        "timestamp": activity.timestamp,
        "level": activity.level.name.lower(),
        "verb": activity.verb_name,
        "verb_id": activity.verb,
        "text": activity.text,
        "ip_address": activity.ip_address,
        "user_agent": activity.user_agent,
        "request_path": activity.request_path,
    }
    if activity.data is not None:
        data["data"] = activity.data
    return data


def log_record(log: SystemLog) -> dict[str, Any]:
    return {
        "date": log.date,
        "level": log.level,
        "source": log.source,
        "discovery_id": log.discovery_id,
        "module": log.module,
        "message": log.message,
    }


def _verb(client: OctoxLabs, value: str) -> int:
    """A verb's id, from its id or its name, such as ``created`` or ``logged in successfully``."""
    if value.isdigit():
        return int(value)
    verbs = client.activities.verbs(search=value)
    exact = [verb for verb in verbs if verb.name.lower() == value.lower()]
    if len(exact) == 1 or len(verbs) == 1:
        return (exact or verbs)[0].id
    if not verbs:
        raise CLIError(
            f"No kind of activity is called {value}",
            exit_code=ExitCode.NOT_FOUND,
            hint="List them with: octoxlabs activities verbs",
        )
    names = ", ".join(repr(verb.name) for verb in verbs[:8])
    raise CLIError(
        f"{len(verbs)} kinds of activity match {value}: {names}",
        exit_code=ExitCode.USAGE,
        hint="Give its whole name or its id, as listed by: octoxlabs activities verbs",
    )


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs activities list
  octoxlabs activities list --user admin --user 7 --level error
  octoxlabs activities list --verb "logged in unsuccessfully" --all -o jsonl
  octoxlabs activities list --anonymous
  octoxlabs activities list --search "removed connection"
  octoxlabs activities list --since 24h
  octoxlabs activities list --since 2026-12-01 --until 2026-12-07 --all -o jsonl
""",
)
def list_activities(
    ctx: typer.Context,
    user: Annotated[
        list[str] | None,
        typer.Option("--user", "-u", metavar="USER", show_default=False, help="Only this user's; repeatable."),
    ] = None,
    anonymous: Annotated[
        bool,
        typer.Option(
            "--anonymous",
            help="Only activities without a user: requests that were not signed in, and those of deleted users.",
        ),
    ] = False,
    level: Annotated[Level | None, typer.Option(show_default=False, help="Only activities of this level.")] = None,
    verb: Annotated[
        str | None,
        typer.Option(
            metavar="VERB", show_default=False, help="Only this kind of activity, by its name or id; see verbs."
        ),
    ] = None,
    search: Annotated[
        str | None,
        typer.Option(
            "--search", "-s", show_default=False, help="Words that must all appear: a user, an address or the text."
        ),
    ] = None,
    since: SinceOption = None,
    until: UntilOption = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List activities, newest first."""
    out = Output.choose(output)
    if anonymous and user:
        raise typer.BadParameter("give --user or --anonymous, not both", param_hint="--anonymous")
    window = choose_window(limit, fetch_all, page_number)
    since_at, until_at = moment_range(since, until)
    client = get_state(ctx).client
    user_ids = [lookup.user(client, value).id for value in dict.fromkeys(user or [])]
    verb_id = _verb(client, verb) if verb is not None else None
    level_value = ActivityLevel[level.name] if level is not None else None
    listing = Listing(
        lambda page, size: client.activities.list(
            user_ids=user_ids,
            anonymous=anonymous,
            level=level_value,
            verb=verb_id,
            search=search,
            since=since_at,
            until=until_at,
            page=page,
            size=size,
        ),
        window,
    )
    shown = out.rows((record(activity) for activity in listing), COLUMNS)
    mention_more(out, listing.total, shown, "activities", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs activities get 884\n")
def get_activity(
    ctx: typer.Context,
    activity_id: Annotated[int, typer.Argument(metavar="ID", help="The activity's id.")],
    output: OutputOption = None,
) -> None:
    """Show an activity, with the record it was about as it was."""
    out = Output.choose(output)
    out.object(record(get_state(ctx).client.activities.get(activity_id)))


@app.command(
    "verbs", epilog="[bold]Examples[/bold]\n\n  octoxlabs activities verbs\n  octoxlabs activities verbs -s otp\n"
)
def list_verbs(
    ctx: typer.Context,
    search: Annotated[
        str | None, typer.Option("--search", "-s", show_default=False, help="Only kinds whose name has this.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """List the kinds of activity, for list --verb."""
    out = Output.choose(output)
    verbs = get_state(ctx).client.activities.verbs(search=search)
    out.rows(({"id": verb.id, "name": verb.name} for verb in verbs), (Column("id", "ID"), Column("name", "Verb")))


LogLevelOption = Annotated[
    LogLevel | None,
    typer.Option("--level", show_default=False, help="Only logs of this level."),
]
SourceOption = Annotated[
    str | None,
    typer.Option(
        "--source",
        "--adapter",
        metavar="SOURCE",
        show_default=False,
        help="Only the logs of this adapter, by its slug, or of this part of the platform, such as discovery.",
    ),
]
ModuleOption = Annotated[str | None, typer.Option(show_default=False, help="Only the logs of this module.")]
DiscoveryOption = Annotated[
    int | None,
    typer.Option("--discovery", "-d", metavar="ID", show_default=False, help="Only the logs of this discovery."),
]
TextOption = Annotated[
    str | None,
    typer.Option("--text", "-s", show_default=False, help="Only logs whose message holds this phrase."),
]


def _level(value: LogLevel | None) -> str | None:
    return value.value.upper() if value is not None else None


@system_app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs activities system list
  octoxlabs activities system list --discovery 158 --level warning
  octoxlabs activities system list --source aws-eks --text "timed out" --all -o jsonl
  octoxlabs activities system list --level error --since 6h

The whole log of a discovery downloads as a file with: octoxlabs discoveries logs ID
""",
)
def list_system_logs(
    ctx: typer.Context,
    level: LogLevelOption = None,
    source: SourceOption = None,
    module: ModuleOption = None,
    discovery: DiscoveryOption = None,
    text: TextOption = None,
    since: SinceOption = None,
    until: UntilOption = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the system logs, newest first."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    since_at, until_at = moment_range(since, until)
    activities = get_state(ctx).client.activities
    listing = Listing(
        lambda page, size: activities.system_logs(
            level=_level(level),
            source=source,
            module=module,
            discovery_id=discovery,
            text=text,
            since=since_at,
            until=until_at,
            page=page,
            size=size,
        ),
        window,
    )
    shown = out.rows((log_record(log) for log in listing), LOG_COLUMNS)
    mention_more(out, listing.total, shown, "logs", window)


@system_app.command(
    "clear",
    epilog="""[bold]Examples[/bold]

  octoxlabs activities system clear --level debug
  octoxlabs activities system clear --discovery 120 --yes
  octoxlabs activities system clear --until 2026-11-30 --yes   # everything before December
  octoxlabs activities system clear --yes            # every system log

The logs are deleted on the server after the command returns.
""",
)
def clear_system_logs(
    ctx: typer.Context,
    level: LogLevelOption = None,
    source: SourceOption = None,
    module: ModuleOption = None,
    discovery: DiscoveryOption = None,
    text: TextOption = None,
    since: SinceOption = None,
    until: UntilOption = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete the system logs the filters match; with no filter, every system log."""
    out = Output.choose(output)
    since_at, until_at = moment_range(since, until)
    activities = get_state(ctx).client.activities
    level_name = _level(level)
    given = {
        key: value
        for key, value in {
            "level": level_name,
            "source": source,
            "module": module,
            "discovery": discovery,
            "text": text,
            "since": since_at.isoformat() if since_at is not None else None,
            "until": until_at.isoformat() if until_at is not None else None,
        }.items()
        if value is not None
    }
    count = activities.system_logs(
        level=level_name,
        source=source,
        module=module,
        discovery_id=discovery,
        text=text,
        since=since_at,
        until=until_at,
        size=1,
    ).count
    described = ", ".join(f"{key} {value}" for key, value in given.items())
    prompts.confirm(
        f"Delete {count} system logs ({described})?" if given else f"Delete every system log, {count} of them?",
        yes=yes,
        action="Clearing system logs",
    )
    activities.clear_system_logs(
        level=level_name,
        source=source,
        module=module,
        discovery_id=discovery,
        text=text,
        since=since_at,
        until=until_at,
    )
    out.object({"cleared": count, "filters": given}, summary=f"Clearing {count} system logs")
