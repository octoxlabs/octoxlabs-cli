"""``octoxlabs discoveries``: list discoveries, start one, and wait for it to finish."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs, WaitTimeoutError
from octoxlabs.models import Discovery, DiscoveryStatus

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.settings import parse_seconds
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
    Column("is_adapterized", "Selected connections"),
)


def record(discovery: Discovery) -> dict[str, Any]:
    """A discovery as the commands show it."""
    return {
        "id": discovery.id,
        "status": discovery.status.name.lower(),
        "progress": discovery.progress,
        "description": discovery.description,
        "created_at": discovery.created_at,
        "started_at": discovery.started_at,
        "ended_at": discovery.ended_at,
        "is_adapterized": discovery.is_adapterized,
    }


def _check_seconds(value: float | None) -> float | None:
    if value is not None and parse_seconds(str(value)) is None:
        raise typer.BadParameter(f"must be a number of seconds greater than 0, not {value:g}")
    return value


IntervalOption = Annotated[
    float,
    typer.Option(
        "--interval", metavar="SECONDS", callback=_check_seconds, help="Seconds between two checks of the status."
    ),
]
WaitTimeoutOption = Annotated[
    float | None,
    typer.Option(
        "--wait-timeout",
        metavar="SECONDS",
        callback=_check_seconds,
        show_default=False,
        help="Stop waiting after this many seconds, with exit code 12; the discovery goes on running. "
        "No limit by default.",
    ),
]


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

  octoxlabs discoveries start
  octoxlabs discoveries start --wait
  octoxlabs discoveries start -c 12 -c 15 --wait --wait-timeout 3600
""",
)
def start_discovery(
    ctx: typer.Context,
    connection: Annotated[
        list[int] | None,
        typer.Option(
            "--connection",
            "-c",
            metavar="ID",
            show_default=False,
            help="Fetch only this connection; repeat it for more. Every enabled connection by default.",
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
    """Start a discovery. While another one runs, it waits as pending."""
    out = Output.choose(output)
    client = get_state(ctx).client
    discovery = client.discoveries.start(connection_ids=connection)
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
            hint="The discovery's logs in the web interface say why.",
        )
