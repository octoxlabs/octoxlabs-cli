"""``octoxlabs discoveries``: list discoveries, start one, and wait for it to finish."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs, WaitTimeoutError
from octoxlabs.models import Discovery, DiscoveryStatus

from octoxlabs_cli.commands._options import IntervalOption, OutputOption, WaitTimeoutOption, split_commas, split_ids
from octoxlabs_cli.commands.activities import LogLevel
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, format_duration
from octoxlabs_cli.state import get_state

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
    discovery = get_state(ctx).client.discoveries.last()
    if discovery is None:
        raise CLIError(
            "No discovery has started yet",
            exit_code=ExitCode.NOT_FOUND,
            hint="Start one with: octoxlabs discoveries start",
        )
    out.object(record(discovery))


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
            raise CLIError(
                str(error),
                exit_code=ExitCode.WAIT_TIMEOUT,
                hint=f"It goes on running on the server. Wait again with: octoxlabs discoveries wait {discovery_id}",
            ) from error

    out.object(record(discovery))
    if discovery.status is not DiscoveryStatus.DONE:
        raise CLIError(
            f"Discovery {discovery_id} ended with the status {discovery.status.name.lower()}",
            exit_code=ExitCode.JOB_FAILED,
            hint=f"Its logs say why: octoxlabs discoveries logs {discovery_id} -O - --level error",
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
