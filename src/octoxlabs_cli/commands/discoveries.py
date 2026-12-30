"""``octoxlabs discoveries``: list discoveries, start one, and wait for it to finish."""

from __future__ import annotations

import logging
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs, OctoxLabsError, WaitTimeoutError
from octoxlabs.models import (
    Discovery,
    DiscoveryConnection,
    DiscoveryConnectionStatus,
    DiscoveryStatus,
    DiscoveryStep,
    DiscoveryStepStatus,
    Inventory,
)
from rich.console import Group
from rich.markup import escape

from octoxlabs_cli import inventories
from octoxlabs_cli.commands._options import IntervalOption, OutputOption, WaitTimeoutOption, split_commas, split_ids
from octoxlabs_cli.commands.activities import LogLevel
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, format_duration, table_of
from octoxlabs_cli.state import get_state

logger = logging.getLogger(__name__)

app = typer.Typer(
    name="discoveries",
    help="Discoveries: the runs that fetch assets from the adapters and build the inventories.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

STATUSES = {status.name.lower(): status for status in DiscoveryStatus}
COLUMNS = (
    Column("id", "ID"),
    Column("status", "Status"),
    Column("progress", "Progress"),
    Column("started_at", "Started"),
    Column("ended_at", "Ended"),
    Column("duration", "Duration"),
    Column("full_discovery", "Full discovery"),
)


def record(discovery: Discovery) -> dict[str, Any]:
    """A discovery as the commands show it.

    The duration of a running discovery is the time so far. A full discovery fetched every connection; the
    others fetched only selected connections.
    """
    duration = None
    if discovery.started_at is not None:
        ended_at = discovery.ended_at or datetime.now(discovery.started_at.tzinfo)
        duration = ended_at - discovery.started_at
    return {
        "id": discovery.id,
        "status": discovery.status.name.lower(),
        "progress": discovery.progress,
        "description": discovery.description,
        "created_at": discovery.created_at,
        "started_at": discovery.started_at,
        "ended_at": discovery.ended_at,
        "duration": None if duration is None else format_duration(duration, seconds=True),
        "duration_seconds": None if duration is None else max(int(duration.total_seconds()), 0),
        "full_discovery": not discovery.is_adapterized,
    }


CONNECTION_STATUSES = {
    DiscoveryConnectionStatus.IN_PROGRESS: "running",
    DiscoveryConnectionStatus.SUCCESS: "success",
    DiscoveryConnectionStatus.ERROR: "error",
    DiscoveryConnectionStatus.QUEUED: "queued",
}
CONNECTION_COLUMNS = (
    Column("connection_id", "Connection"),
    Column("connection", "Name"),
    Column("adapter", "Adapter"),
    Column("inventory", "Inventory"),
    Column("status", "Status"),
    Column("duration", "Duration"),
    Column("queued", "Queued"),
    Column("error", "Error"),
)
ERROR_PREVIEW = 100
"""How much of a logged error the table shows; JSON has all of it."""


def connection_record(row: DiscoveryConnection) -> dict[str, Any]:
    """How a connection fared at one inventory, as the commands show it."""
    first_line = (row.last_log or "").splitlines()[0] if row.last_log else None
    if first_line is not None and len(first_line) > ERROR_PREVIEW:
        first_line = first_line[: ERROR_PREVIEW - 1] + "…"
    return {
        "connection_id": row.connection_id,
        "connection": row.connection_name,
        "adapter": row.adapter_slug,
        "inventory": _inventory_name(row.inventory),
        "status": CONNECTION_STATUSES.get(row.status, str(int(row.status))),
        "has_errors": row.has_errors,
        "started_at": row.started_at,
        "ended_at": row.ended_at,
        "duration": None if row.duration is None else format_duration(row.duration, seconds=True),
        "duration_seconds": None if row.duration is None else round(row.duration.total_seconds(), 3),
        "queued": None if row.queue_duration is None else format_duration(row.queue_duration, seconds=True),
        "error": first_line,
        "last_log": row.last_log,
    }


def _inventory_name(value: str) -> str:
    """The command-line name of an inventory the server names, such as devices for device."""
    try:
        return inventories.name_of(Inventory(value)) or value
    except ValueError:
        return value


def failing_connections(rows: list[DiscoveryConnection]) -> list[str]:
    """The connections that left errors, each once, as ``name (adapter)``."""
    return list(dict.fromkeys(f"{row.connection_name} ({row.adapter_slug})" for row in rows if row.has_errors))


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs discoveries list
  octoxlabs discoveries list --status running,pending
  octoxlabs discoveries list --status done --full   # the ones searches can read
  octoxlabs discoveries list --all -o jsonl
""",
)
def list_discoveries(
    ctx: typer.Context,
    status: Annotated[
        list[str] | None,
        typer.Option(
            "--status",
            metavar="STATUS",
            show_default=False,
            help="Only discoveries in this status: running, done, error or pending. Repeat it, or separate "
            "statuses with commas.",
        ),
    ] = None,
    full: Annotated[
        bool | None,
        typer.Option(
            "--full/--selected",
            show_default=False,
            help="Only discoveries of every connection, which have an inventory of their own; or only those of "
            "selected connections.",
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List discoveries, the newest first."""
    out = Output.choose(output)
    statuses = _parse_statuses(status)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client

    adapterized = None if full is None else not full
    listing = Listing(
        lambda page, size: client.discoveries.list(statuses=statuses, adapterized=adapterized, page=page, size=size),
        window,
    )
    shown = out.rows((record(discovery) for discovery in listing), COLUMNS)
    mention_more(out, listing.total, shown, "discoveries", window)


def _parse_statuses(values: list[str] | None) -> list[DiscoveryStatus] | None:
    names = [name.strip().lower() for value in values or [] for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in STATUSES]
    if unknown:
        raise typer.BadParameter(
            f"unknown status {', '.join(unknown)}; use {', '.join(STATUSES)}", param_hint="--status"
        )
    return [STATUSES[name] for name in names] or None


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs discoveries get 42\n")
def get_discovery(
    ctx: typer.Context,
    discovery_id: Annotated[int, typer.Argument(metavar="ID", help="The discovery's id.")],
    output: OutputOption = None,
) -> None:
    """Show a discovery."""
    out = Output.choose(output)
    out.object(record(get_state(ctx).client.discoveries.get(discovery_id)))


@app.command("last", epilog="[bold]Examples[/bold]\n\n  octoxlabs discoveries last -o json\n")
def last_discovery(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the most recent discovery, whether it is running or has ended."""
    out = Output.choose(output)
    out.object(record(_last(get_state(ctx).client)))


def _last(client: OctoxLabs) -> Discovery:
    discovery = client.discoveries.last()
    if discovery is None:
        raise CLIError(
            "No discovery has started yet",
            exit_code=ExitCode.NOT_FOUND,
            hint="Start one with: octoxlabs discoveries start",
        )
    return discovery


@app.command(
    "connections",
    epilog="""[bold]Examples[/bold]

  octoxlabs discoveries connections                  # of the most recent discovery
  octoxlabs discoveries connections 164
  octoxlabs discoveries connections 164 --failing
  octoxlabs discoveries connections --failing --inventory devices -o json

A row is a connection fetching one inventory. A connection can succeed and still log an error, when some of its
targets failed, as a host that does not answer: --failing shows those too. JSON has the whole error in last_log;
the discovery's full logs are in: octoxlabs discoveries logs ID
""",
)
def discovery_connections(
    ctx: typer.Context,
    discovery_id: Annotated[
        int | None,
        typer.Argument(metavar="ID", show_default=False, help="The discovery; the most recent one by default."),
    ] = None,
    failing: Annotated[
        bool, typer.Option("--failing", help="Only connections that failed, or succeeded with an error logged.")
    ] = False,
    inventory: Annotated[
        str | None,
        typer.Option(
            "--inventory", "-i", metavar="INVENTORY", show_default=False, help="Only this inventory, such as devices."
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Show how each connection fared in a discovery, and the errors they left."""
    out = Output.choose(output)
    client = get_state(ctx).client
    kind = inventories.parse(inventory)
    if discovery_id is None:
        discovery_id = _last(client).id
    rows = client.discoveries.connections(discovery_id, inventory=kind.value if kind is not None else None)
    shown = [row for row in rows if row.has_errors] if failing else rows
    out.rows((connection_record(row) for row in shown), CONNECTION_COLUMNS)
    failed = failing_connections(rows)
    if failing and not failed:
        out.message(f"No connection left errors in discovery {discovery_id}.")
    elif failed and not failing:
        out.message(
            f"{_connections(len(failed))} left errors: {', '.join(failed)}. "
            f"Only those: octoxlabs discoveries connections {discovery_id} --failing"
        )


def _connections(count: int) -> str:
    return f"{count} connection{'' if count == 1 else 's'}"


STEP_STATUSES = {
    DiscoveryStepStatus.QUEUED: "queued",
    DiscoveryStepStatus.IN_PROGRESS: "running",
    DiscoveryStepStatus.ERROR: "error",
    DiscoveryStepStatus.DONE: "done",
}
"""The steps' statuses, in the order the web interface groups them."""
STEP_COLUMNS = (
    Column("name", "Operation"),
    Column("status", "Status"),
    Column("duration", "Duration"),
    Column("queued", "Queued"),
)
_STEP_WORDS = {"ais": "AIs", "cves": "CVEs"}


def step_name(step: str) -> str:
    """An operation's name for people: Run Case Rules for run_case_rules."""
    return " ".join(_STEP_WORDS.get(word, word.capitalize()) for word in step.split("_"))


def step_record(step: DiscoveryStep) -> dict[str, Any]:
    """An operation of a discovery as the commands show it; one that is running has lasted until now."""
    duration = step.duration
    if step.status is DiscoveryStepStatus.IN_PROGRESS and step.started_at is not None:
        duration = max(datetime.now(step.started_at.tzinfo) - step.started_at, timedelta())
    return {
        "id": step.id,
        "step": step.name,
        "name": step_name(step.name),
        "status": STEP_STATUSES.get(step.status, str(int(step.status))),
        "started_at": step.started_at,
        "ended_at": step.ended_at,
        "duration": None if duration is None else format_duration(duration, seconds=True),
        "duration_seconds": None if duration is None else round(duration.total_seconds(), 3),
        "queued": None if step.queue_duration is None else format_duration(step.queue_duration, seconds=True),
    }


def _grouped(steps: Iterable[DiscoveryStep]) -> list[DiscoveryStep]:
    """The steps by status, those of one status in the order they were queued."""
    order = list(STEP_STATUSES)
    return sorted(steps, key=lambda step: order.index(step.status) if step.status in order else len(order))


def _counts(names: Iterable[str]) -> str:
    return ", ".join(f"{count} {name}" for name, count in Counter(names).items())


@app.command(
    "steps",
    epilog="""[bold]Examples[/bold]

  octoxlabs discoveries steps                        # of the most recent discovery
  octoxlabs discoveries steps 213
  octoxlabs discoveries steps 213 --status error
  octoxlabs discoveries steps --status queued,running -o json

Once the connections are fetched, a discovery runs these operations to build the inventories: Discovery Operations
in the web interface. Some run several times. Queued says how long an operation waited before it started.
""",
)
def discovery_steps(
    ctx: typer.Context,
    discovery_id: Annotated[
        int | None,
        typer.Argument(metavar="ID", show_default=False, help="The discovery; the most recent one by default."),
    ] = None,
    status: Annotated[
        list[str] | None,
        typer.Option(
            "--status",
            metavar="STATUS",
            show_default=False,
            help="Only operations in this status: queued, running, error or done. Repeat it, or separate statuses "
            "with commas.",
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Show the operations a discovery runs after it fetched its connections, by status."""
    out = Output.choose(output)
    wanted = [name.lower() for name in split_commas(status) or ()]
    unknown = [name for name in wanted if name not in STEP_STATUSES.values()]
    if unknown:
        raise typer.BadParameter(
            f"unknown status {', '.join(unknown)}; use {', '.join(STEP_STATUSES.values())}", param_hint="--status"
        )
    client = get_state(ctx).client
    if discovery_id is None:
        discovery_id = _last(client).id
    records = [step_record(step) for step in _grouped(client.discoveries.steps(discovery_id))]
    out.rows((item for item in records if not wanted or item["status"] in wanted), STEP_COLUMNS)
    if records:
        out.message(f"Discovery {discovery_id}: {_counts(item['status'] for item in records)}")
    else:
        out.message(f"Discovery {discovery_id} has no operations yet; they start once its connections are fetched.")


@app.command(
    "progress",
    epilog="""[bold]Examples[/bold]

  octoxlabs discoveries progress                     # of the most recent discovery
  octoxlabs discoveries progress 213 -o json | jq '.steps[] | select(.status == "error")'
  octoxlabs discoveries progress --watch

A discovery has two stages: it fetches its connections, then runs the operations that build the inventories.
--watch follows both at a terminal and writes them once the discovery has ended, with exit code 11 when it ended
with an error.
""",
)
def discovery_progress(
    ctx: typer.Context,
    discovery_id: Annotated[
        int | None,
        typer.Argument(metavar="ID", show_default=False, help="The discovery; the most recent one by default."),
    ] = None,
    watch: Annotated[bool, typer.Option("--watch", "-w", help="Follow the discovery until it ends.")] = False,
    interval: IntervalOption = 5,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Show both stages of a discovery: its connections, then the operations that follow."""
    out = Output.choose(output)
    if wait_timeout is not None and not watch:
        raise typer.BadParameter("--wait-timeout goes with --watch", param_hint="--wait-timeout")
    client = get_state(ctx).client
    if discovery_id is None:
        discovery_id = _last(client).id
    if not watch:
        discovery = client.discoveries.get(discovery_id)
        _write_progress(out, discovery, *_stages(client, discovery_id))
        return
    with out.progress(f"Discovery {discovery_id}: waiting") as progress:

        def show(current: Discovery) -> None:
            if not current.is_finished:
                progress.update(_live(current, *_stages(client, current.id)))

        try:
            discovery = client.discoveries.wait(discovery_id, interval=interval, timeout=wait_timeout, on_update=show)
        except WaitTimeoutError as error:
            raise _still_running(error, discovery_id) from error
    _write_progress(out, discovery, *_stages(client, discovery_id))
    if discovery.status is not DiscoveryStatus.DONE:
        raise CLIError(
            f"Discovery {discovery_id} ended with the status {discovery.status.name.lower()}",
            exit_code=ExitCode.JOB_FAILED,
        )


def _stages(client: OctoxLabs, discovery_id: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    connections = [connection_record(row) for row in client.discoveries.connections(discovery_id)]
    return connections, [step_record(step) for step in _grouped(client.discoveries.steps(discovery_id))]


def _write_progress(
    out: Output, discovery: Discovery, connections: Sequence[dict[str, Any]], steps: Sequence[dict[str, Any]]
) -> None:
    shown = record(discovery)
    out.object(
        {"discovery": shown, "connections": connections, "steps": steps},
        view=Group(
            f"Discovery {discovery.id}: {shown['status']}, {discovery.progress:.0f}%"
            + (f", {shown['duration']}" if shown["duration"] else ""),
            table_of(connections, CONNECTION_COLUMNS, title="Connections"),
            table_of(steps, STEP_COLUMNS, title="Operations"),
        ),
    )


def _live(discovery: Discovery, connections: Sequence[dict[str, Any]], steps: Sequence[dict[str, Any]]) -> str:
    """What a terminal shows while a discovery runs: how many are where, and what runs now."""
    lines = [f"Discovery {discovery.id}: {discovery.status.name.lower()}, {discovery.progress:.0f}%"]
    for title, items, name in (("Connections", connections, "connection"), ("Operations", steps, "name")):
        if items:
            lines.append(f"{title}: {_counts(item['status'] for item in items)}")
            running = [str(item[name]) for item in items if item["status"] == "running"]
            if running:
                lines.append(f"  now: {', '.join(dict.fromkeys(running))}")
    return escape("\n".join(lines))


def _still_running(error: WaitTimeoutError, discovery_id: int) -> CLIError:
    return CLIError(
        str(error),
        exit_code=ExitCode.WAIT_TIMEOUT,
        hint=f"It goes on running on the server. Wait again with: octoxlabs discoveries wait {discovery_id}",
    )


@app.command(
    "start",
    epilog="""[bold]Examples[/bold]

  octoxlabs discoveries start                    # a full discovery: every enabled connection
  octoxlabs discoveries start --wait
  octoxlabs discoveries start --adapter aws-ec2 --adapter azure --adapter wmi --wait
  octoxlabs discoveries start --adapter aws-ec2,azure,wmi
  octoxlabs discoveries start -c 12,15 --wait --wait-timeout 3600

Without --adapter and --connection a discovery is full: it fetches every enabled connection and builds the
inventories anew. With them it fetches only those connections and updates the inventories of the full discovery
before it; lists show it with Full discovery: no.

--adapter takes an adapter's slug, name or id and fetches its enabled connections; standard error names them
before the discovery starts. Find adapters and their slugs with: octoxlabs adapters list --configured --search aws
and an adapter's connections with: octoxlabs connections list --adapter aws-ec2
""",
)
def start_discovery(
    ctx: typer.Context,
    connection: Annotated[
        list[str] | None,
        typer.Option(
            "--connection",
            "-c",
            metavar="ID",
            show_default=False,
            help="Fetch only this connection; repeat it, or separate ids with commas, for more. Every enabled "
            "connection by default.",
        ),
    ] = None,
    adapter: Annotated[
        list[str] | None,
        typer.Option(
            "--adapter",
            "-a",
            metavar="ADAPTER",
            show_default=False,
            help="Fetch only the enabled connections of this adapter, by slug, name or id, such as aws-ec2; repeat "
            "it, or separate adapters with commas, for more. With --connection, both.",
        ),
    ] = None,
    wait: Annotated[
        bool,
        typer.Option("--wait", help="Wait for the discovery to finish; exit code 11 when it ends with an error."),
    ] = False,
    interval: IntervalOption = 10,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Start a discovery of every connection, or of some adapters or connections. While another runs, it waits."""
    out = Output.choose(output)
    client = get_state(ctx).client
    connection_ids = split_ids(connection, "--connection") or []
    for value in split_commas(adapter) or ():
        found = lookup.adapter(client, value)
        ids = [item.id for item in client.connections.iter(adapter_id=found.id, enabled=True)]
        if not ids:
            raise CLIError(
                f"The adapter {found.slug} ({found.name}) has no enabled connection",
                exit_code=ExitCode.NOT_FOUND,
                hint=f"See its connections with: octoxlabs connections list --adapter {found.slug}",
            )
        out.message(f"{found.slug} ({found.name}): connection {', '.join(map(str, ids))}")
        connection_ids += [item for item in ids if item not in connection_ids]
    discovery = client.discoveries.start(connection_ids=connection_ids or None)
    if wait:
        out.message(f"Started discovery {discovery.id}")
        _wait(out, client, discovery.id, interval=interval, timeout=wait_timeout)
        return
    out.object(record(discovery))
    out.message(f"Started discovery {discovery.id}. Wait for it with: octoxlabs discoveries wait {discovery.id}")


@app.command(
    "wait",
    epilog="""[bold]Examples[/bold]

  octoxlabs discoveries wait 42
  octoxlabs discoveries wait 42 --interval 30 --wait-timeout 7200
""",
)
def wait_for_discovery(
    ctx: typer.Context,
    discovery_id: Annotated[int, typer.Argument(metavar="ID", help="The discovery's id.")],
    interval: IntervalOption = 10,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Wait for a discovery to finish, and show it. Exit code 11 when it ends with an error."""
    out = Output.choose(output)
    _wait(out, get_state(ctx).client, discovery_id, interval=interval, timeout=wait_timeout)


def _wait(out: Output, client: OctoxLabs, discovery_id: int, *, interval: float, timeout: float | None) -> None:
    with out.progress(f"Discovery {discovery_id}: waiting") as progress:
        try:
            discovery = client.discoveries.wait(
                discovery_id,
                interval=interval,
                timeout=timeout,
                on_update=lambda current: progress.update(
                    f"Discovery {current.id}: {current.status.name.lower()}, {current.progress:.0f}%"
                ),
            )
        except WaitTimeoutError as error:
            raise _still_running(error, discovery_id) from error

    out.object(record(discovery))
    if discovery.status is not DiscoveryStatus.DONE:
        raise CLIError(
            f"Discovery {discovery_id} ended with the status {discovery.status.name.lower()}",
            exit_code=ExitCode.JOB_FAILED,
            hint=f"See which connections failed with: octoxlabs discoveries connections {discovery_id} --failing",
        )
    _warn_about_failing_connections(out, client, discovery_id)


def _warn_about_failing_connections(out: Output, client: OctoxLabs, discovery_id: int) -> None:
    """Say which connections left errors in a discovery that ended done; a failure to find out is not one."""
    try:
        failed = failing_connections(client.discoveries.connections(discovery_id))
    except OctoxLabsError as error:
        logger.debug("Could not read the connections of discovery %s", discovery_id, exc_info=error)
        return
    if failed:
        out.warning(
            f"Discovery {discovery_id} is done, but {_connections(len(failed))} left errors: {', '.join(failed)}. "
            f"See them with: octoxlabs discoveries connections {discovery_id} --failing"
        )


@app.command(
    "logs",
    epilog="""[bold]Examples[/bold]

  octoxlabs discoveries logs 158                     # saved here, as discovery-158-....log
  octoxlabs discoveries logs 158 -O logs/
  octoxlabs discoveries logs 158 -O - --level error
  octoxlabs discoveries logs 158 -O - | grep -i timeout
  octoxlabs discoveries logs 158 --source aws-eks -O aws-eks.log --force

A long discovery has many logs: the server may take minutes to send them.
""",
)
def download_logs(
    ctx: typer.Context,
    discovery_id: Annotated[int, typer.Argument(metavar="ID", help="The discovery's id.")],
    file: Annotated[
        Path | None,
        typer.Option(
            "--file",
            "-O",
            metavar="PATH",
            show_default=False,
            help="Where to save the logs: a directory (the current one by default) or a file name; - writes them "
            "to standard output.",
        ),
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Replace a file that is there already.")] = False,
    level: Annotated[
        LogLevel | None, typer.Option("--level", show_default=False, help="Only logs of this level.")
    ] = None,
    source: Annotated[
        str | None,
        typer.Option(
            "--source",
            "--adapter",
            metavar="SOURCE",
            show_default=False,
            help="Only the logs of this adapter, by its slug, or of this part of the platform, such as discovery.",
        ),
    ] = None,
    module: Annotated[str | None, typer.Option(show_default=False, help="Only the logs of this module.")] = None,
    text: Annotated[
        str | None, typer.Option("--text", "-s", show_default=False, help="Only logs whose message holds this phrase.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Download a discovery's logs as a text file, one log a line, like Download Discovery Log in the web."""
    out = Output.choose(output)
    client = get_state(ctx).client
    filters: dict[str, Any] = {
        "level": level.value.upper() if level else None,
        "source": source,
        "module": module,
        "text": text,
    }
    target = file or Path()
    if str(target) == "-":
        sys.stdout.flush()
        client.discoveries.download_logs_to(discovery_id, sys.stdout.buffer, **filters)
        sys.stdout.buffer.flush()
        return
    try:
        path = client.discoveries.download_logs(discovery_id, target, overwrite=force, **filters)
    except FileExistsError as error:
        raise CLIError(
            f"{error.filename} is there already",
            exit_code=ExitCode.USAGE,
            hint="Pass --force to replace it, or give -O another path.",
        ) from None
    except OSError as error:
        raise CLIError(
            f"Could not save the logs of discovery {discovery_id} to {target}: {error.strerror or error}",
            hint="Give -O a path you can write to.",
        ) from None
    out.message(f"Saved the logs of discovery {discovery_id} to {path}")
