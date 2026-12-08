"""``octoxlabs settings schedules``: when full discoveries run on their own.

A schedule runs a full discovery at a time of day, or every 15 or 30 minutes or 1 to 11 hours, on chosen days of
the week. Times are in the server's time zone.
"""

from __future__ import annotations

import re
from datetime import time, timedelta
from typing import Annotated, Any

import typer
from octoxlabs.models import DiscoverySchedule

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="schedules",
    help="When full discoveries run on their own: at a time of day, or every so often.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

COLUMNS = (
    Column("id", "ID"),
    Column("runs", "Runs"),
    Column("days", "Days"),
    Column("enabled", "Enabled"),
)

# Day numbers as the server stores them: 0 is Sunday.
DAY_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
FULL_DAY_NAMES = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")
DAY_SETS = {
    "daily": tuple(range(7)),
    "weekdays": (1, 2, 3, 4, 5),
    "weekends": (0, 6),
}
INTERVAL = re.compile(r"(?P<amount>\d+)\s*(?P<unit>m|min|mins|minutes?|h|hours?)", re.IGNORECASE)

ScheduleIdArgument = Annotated[int, typer.Argument(metavar="ID", help="The schedule's id.")]
AtOption = Annotated[
    str | None,
    typer.Option(metavar="HH:MM", show_default=False, help="Run at this time of day, in the server's time zone."),
]
EveryOption = Annotated[
    str | None,
    typer.Option(metavar="INTERVAL", show_default=False, help="Run every 15m or 30m, or every 1h to 11h."),
]
DaysOption = Annotated[
    str | None,
    typer.Option(
        metavar="DAYS",
        show_default=False,
        help="daily, weekdays, weekends, or days such as mon,wed,fri.",
    ),
]

EXAMPLES = """
Times are in the server's time zone. A discovery runs every 15 or 30 minutes, or every 1 to 11 hours.
"""


def record(schedule: DiscoverySchedule) -> dict[str, Any]:
    """A schedule as the commands show it."""
    if schedule.every is not None:
        runs = f"every {format_interval(schedule.every)}"
    elif schedule.at is not None:
        runs = f"at {schedule.at:%H:%M}"
    else:
        runs = None
    return {
        "id": schedule.id,
        "runs": runs,
        "at": f"{schedule.at:%H:%M}" if schedule.at is not None else None,
        "every": format_interval(schedule.every) if schedule.every is not None else None,
        "days": format_days(schedule.days),
        "enabled": schedule.enabled,
    }


def format_interval(every: timedelta) -> str:
    minutes = int(every.total_seconds()) // 60
    return f"{minutes // 60}h" if minutes % 60 == 0 else f"{minutes}m"


def format_days(days: list[int]) -> str:
    chosen = tuple(sorted(set(days)))
    for name, members in DAY_SETS.items():
        if chosen == members:
            return name
    return ",".join(DAY_NAMES[day] for day in chosen if 0 <= day < len(DAY_NAMES))


def parse_days(value: str) -> list[int]:
    """Days of the week from names such as ``mon,wed`` or ``weekdays``."""
    days: set[int] = set()
    for part in (part.strip().lower() for part in value.split(",")):
        if part in DAY_SETS:
            days.update(DAY_SETS[part])
        elif part in DAY_NAMES or part in FULL_DAY_NAMES:
            days.add(DAY_NAMES.index(part[:3]))
        elif part:
            raise typer.BadParameter(
                f"{part} is not a day; use daily, weekdays, weekends, or sun, mon, tue, wed, thu, fri and sat",
                param_hint="--days",
            )
    if not days:
        raise typer.BadParameter("give one or more days", param_hint="--days")
    return sorted(days)


def parse_at(value: str) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError:
        raise typer.BadParameter(f"{value} is not a time of day such as 04:30", param_hint="--at") from None


def parse_every(value: str) -> timedelta:
    match = INTERVAL.fullmatch(value.strip())
    if match is None:
        raise typer.BadParameter(f"{value} is not an interval such as 30m or 2h", param_hint="--every")
    amount = int(match["amount"])
    every = timedelta(hours=amount) if match["unit"].lower().startswith("h") else timedelta(minutes=amount)
    if every not in (timedelta(minutes=15), timedelta(minutes=30)) and not (
        every.total_seconds() % 3600 == 0 and 1 <= every.total_seconds() // 3600 <= 11
    ):
        raise typer.BadParameter("a discovery runs every 15m or 30m, or every 1h to 11h", param_hint="--every")
    return every


def _when(at: str | None, every: str | None) -> tuple[time | None, timedelta | None]:
    if at is not None and every is not None:
        raise typer.BadParameter("give one of --at and --every")
    return (parse_at(at) if at is not None else None), (parse_every(every) if every is not None else None)


@app.command(
    "list",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs settings schedules list\n",
)
def list_schedules(
    ctx: typer.Context,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the discovery schedules."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    schedules = get_state(ctx).client.discovery_schedules
    listing = Listing(lambda page, size: schedules.list(page=page, size=size), window)
    shown = out.rows((record(schedule) for schedule in listing), COLUMNS)
    mention_more(out, listing.total, shown, "schedules", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings schedules get 1\n")
def get_schedule(ctx: typer.Context, schedule_id: ScheduleIdArgument, output: OutputOption = None) -> None:
    """Show a discovery schedule."""
    out = Output.choose(output)
    out.object(record(get_state(ctx).client.discovery_schedules.get(schedule_id)))


@app.command(
    "create",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs settings schedules create --at 04:00
  octoxlabs settings schedules create --every 6h --days weekdays
  octoxlabs settings schedules create --at 22:30 --days mon,wed,fri --disabled
{EXAMPLES}""",
)
def create_schedule(
    ctx: typer.Context,
    at: AtOption = None,
    every: EveryOption = None,
    days: DaysOption = None,
    disabled: Annotated[bool, typer.Option("--disabled", help="Create it turned off.")] = False,
    output: OutputOption = None,
) -> None:
    """Schedule full discoveries."""
    out = Output.choose(output)
    run_at, run_every = _when(at, every)
    if run_at is None and run_every is None:
        raise typer.BadParameter("give one of --at and --every")
    schedule = get_state(ctx).client.discovery_schedules.create(
        at=run_at,
        every=run_every,
        days=parse_days(days) if days is not None else tuple(range(7)),
        enabled=not disabled,
    )
    data = record(schedule)
    out.object(data, summary=f"Created the schedule {schedule.id}: {data['runs']}, {data['days']}")


@app.command(
    "update",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs settings schedules update 1 --at 03:00
  octoxlabs settings schedules update 2 --every 30m --days daily
  octoxlabs settings schedules update 2 --disable
{EXAMPLES}""",
)
def update_schedule(
    ctx: typer.Context,
    schedule_id: ScheduleIdArgument,
    at: AtOption = None,
    every: EveryOption = None,
    days: DaysOption = None,
    enable: Annotated[
        bool | None, typer.Option("--enable/--disable", show_default=False, help="Turn it on or off.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change a discovery schedule. Only the options given change."""
    out = Output.choose(output)
    if at is None and every is None and days is None and enable is None:
        raise typer.BadParameter("give at least one of --at, --every, --days, --enable or --disable")
    run_at, run_every = _when(at, every)
    schedule = get_state(ctx).client.discovery_schedules.update(
        schedule_id,
        at=run_at,
        every=run_every,
        days=parse_days(days) if days is not None else None,
        enabled=enable,
    )
    data = record(schedule)
    state = "" if schedule.enabled else ", disabled"
    out.object(data, summary=f"Updated the schedule {schedule.id}: {data['runs']}, {data['days']}{state}")


@app.command(
    "delete",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings schedules delete 2
  octoxlabs settings schedules delete 2 3 --yes

To keep a schedule but stop it: octoxlabs settings schedules update ID --disable
""",
)
def delete_schedules(
    ctx: typer.Context,
    schedule_ids: Annotated[list[int], typer.Argument(metavar="ID", help="The schedules' ids.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete discovery schedules."""
    out = Output.choose(output)
    schedule_ids = list(dict.fromkeys(schedule_ids))
    schedules = get_state(ctx).client.discovery_schedules
    found = [record(schedules.get(schedule_id)) for schedule_id in schedule_ids]
    described = "; ".join(f"{data['id']} ({data['runs']}, {data['days']})" for data in found)
    plural = "s" if len(found) > 1 else ""
    confirm(f"Delete the schedule{plural} {described}?", yes=yes, action="Deleting schedules")
    for schedule_id in schedule_ids:
        schedules.delete(schedule_id)
    out.object(
        {"deleted": schedule_ids},
        summary=f"Deleted the schedule{plural} {', '.join(map(str, schedule_ids))}",
    )
