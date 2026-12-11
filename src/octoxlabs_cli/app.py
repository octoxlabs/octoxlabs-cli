"""The ``octoxlabs`` command: its root options, its commands, and how errors end a run."""

from __future__ import annotations

import logging
import os
import platform
import sys
from typing import Annotated, Any

import octoxlabs
import typer
from octoxlabs import OctoxLabsError
from typer import rich_utils
from typer.core import TyperGroup

from octoxlabs_cli import inventories
from octoxlabs_cli._version import __version__
from octoxlabs_cli.commands import (
    activities,
    adapters,
    api,
    cases,
    companies,
    connectors,
    contexts,
    dashboards,
    devices,
    discoveries,
    doctor,
    help_command,
    inventory,
    ping,
    queries,
    reports,
    settings,
    transfers,
    upgrade,
    whoami,
)
from octoxlabs_cli.env import (
    ENV_DEBUG,
    ENV_DEV,
    ENV_DEV_TOKEN,
    ENV_DEV_URL,
    ENV_NO_TOKEN_CACHE,
    ENV_NO_UPDATE_CHECK,
    ENV_OUTPUT,
    ENV_TIMEOUT,
    ENV_TOKEN,
    ENV_URL,
    ENV_VERIFY_SSL,
)
from octoxlabs_cli.errors import CLIError, describe
from octoxlabs_cli.output import Output, OutputFormat
from octoxlabs_cli.settings import DEV_URL, Overrides, env_flag, parse_seconds
from octoxlabs_cli.state import State
from octoxlabs_cli.updates import UpdateNotice

logger = logging.getLogger(__name__)

HELP = f"""Work with Octox Labs from the command line.

Connects to the instance at {ENV_URL} with the API token in {ENV_TOKEN}.
"""

EPILOG = f"""[bold]Environment variables[/bold]

  {ENV_URL}              The address of the instance
  {ENV_TOKEN}            API token, from Account Settings → My API Token
  {ENV_VERIFY_SSL}       false to skip TLS certificate checks
  {ENV_NO_TOKEN_CACHE}   true to exchange the token on every run
  {ENV_OUTPUT}           Default output format: table, json or jsonl
  {ENV_TIMEOUT}          Seconds to wait for the server
  {ENV_DEBUG}            true to log HTTP requests to standard error
  {ENV_NO_UPDATE_CHECK}  true to stop looking for new versions

[bold]Developer mode[/bold]

  {ENV_DEV}              true to work with a backend's development server, as --dev does
  {ENV_DEV_URL}          Its address; {DEV_URL} by default. The API is at its root, without /api
  {ENV_DEV_TOKEN}        Its API token; {ENV_TOKEN} when unset

[bold]Scripts and agents[/bold]

  Start with octoxlabs doctor: it checks the settings, the connection and the token, and says what to fix.
  Results go to standard output: a table at a terminal, JSON otherwise. -o jsonl streams a record per line.
  Messages go to standard error. A failure says what went wrong, then a Hint: line on what to do, and ends with
  one of the exit codes below.
  Lists show one page and say on standard error when there are more; --limit N, --page N and --all read more.
  Commands that change or delete things ask first at a terminal; elsewhere they need --yes.
  Inventory searches take a query: octoxlabs help query-syntax explains the query language, and
  octoxlabs devices fields lists the field names. A query that finds nothing says so on standard error.
  Every command's --help, or octoxlabs help COMMAND, has examples.

[bold]Exit codes[/bold]

  0  success             5  authentication       10  server error
  1  error               6  permission denied    11  job failed
  2  invalid usage       7  not found            12  wait timed out
  3  configuration       8  bad request         130  interrupted
  4  connection          9  rate limited
"""


SETUP = "Setup"
"""The help panel of the commands that check and maintain the CLI itself."""


class RootGroup(TyperGroup):
    """Ends the run with a message and an exit code when a command fails."""

    # Typer itself ends the run with 130 on Ctrl-C, and quietly when the reader of a pipe goes away.
    def invoke(self, ctx: Any) -> Any:  # Any: Typer's own Context base class is private.
        try:
            return super().invoke(ctx)
        except BrokenPipeError:
            raise
        except (CLIError, OctoxLabsError, OSError) as error:
            logger.debug("The command failed", exc_info=error)
            state = ctx.find_object(State)
            failure = describe(error, url=state.configured_url() if state else None)
        Output(OutputFormat.TABLE).failure(failure)
        raise typer.Exit(failure.exit_code)


app = typer.Typer(
    name="octoxlabs",
    cls=RootGroup,
    help=HELP,
    epilog=EPILOG,
    no_args_is_help=True,
    rich_markup_mode="rich",
    pretty_exceptions_enable=False,
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 120},
)
app.command(epilog=doctor.EPILOG, rich_help_panel=SETUP)(doctor.doctor)
app.command(epilog=ping.EPILOG, rich_help_panel=SETUP)(ping.ping)
app.command(epilog=whoami.EPILOG, rich_help_panel=SETUP)(whoami.whoami)
app.command(epilog=upgrade.EPILOG, rich_help_panel=SETUP)(upgrade.upgrade)
app.command("help", epilog=help_command.EPILOG, rich_help_panel=SETUP)(help_command.help_)
app.command(epilog=api.EPILOG, rich_help_panel="Developer")(api.api)
app.add_typer(discoveries.app)
app.add_typer(adapters.adapters_app)
app.add_typer(adapters.connections_app)
app.add_typer(connectors.app)
for spec in inventories.SPECS:
    group = inventory.inventory_app(spec)
    if spec is inventories.DEVICES:
        group.add_typer(devices.relations_app)
        group.add_typer(devices.recommendations_app)
    app.add_typer(group, rich_help_panel="Inventories")
    for alias in spec.aliases:
        app.add_typer(inventory.inventory_app(spec), name=alias, hidden=True)
app.add_typer(queries.app)
app.add_typer(cases.app)
app.add_typer(reports.app)
app.add_typer(dashboards.app)
app.add_typer(contexts.tags_app)
app.add_typer(activities.app)
app.add_typer(settings.app)
app.add_typer(companies.app)
app.command("export", epilog=transfers.EXPORT_EPILOG)(transfers.export)
app.command("import", epilog=transfers.IMPORT_EPILOG)(transfers.import_)


def _check_timeout(value: float | None) -> float | None:
    if value is not None and parse_seconds(str(value)) is None:
        raise typer.BadParameter(f"must be a number of seconds greater than 0, not {value:g}")
    return value


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"octoxlabs-cli {__version__}")
        typer.echo(f"octoxlabs SDK {octoxlabs.__version__}")
        typer.echo(f"Python {platform.python_version()}")
        raise typer.Exit


@app.callback()
def root(
    ctx: typer.Context,
    url: Annotated[
        str | None,
        typer.Option(metavar="URL", help=f"The address of the instance. Overrides {ENV_URL}.", show_default=False),
    ] = None,
    verify_ssl: Annotated[
        bool | None,
        typer.Option(
            "--verify-ssl/--no-verify-ssl",
            help=f"Verify the server's TLS certificate. Overrides {ENV_VERIFY_SSL}.",
            show_default=False,
        ),
    ] = None,
    timeout: Annotated[
        float | None,
        typer.Option(
            metavar="SECONDS",
            callback=_check_timeout,
            help=f"Seconds to wait for the server to accept a connection and to answer; 10 and 60 by default. "
            f"Overrides {ENV_TIMEOUT}.",
            show_default=False,
        ),
    ] = None,
    no_token_cache: Annotated[
        bool,
        typer.Option(
            "--no-token-cache",
            help=f"Exchange the API token instead of reusing a cached access token. Overrides {ENV_NO_TOKEN_CACHE}.",
        ),
    ] = False,
    debug: Annotated[
        bool,
        typer.Option(
            "--debug",
            help=f"Log HTTP requests, their bodies with secrets hidden, and timings to standard error. "
            f"Overrides {ENV_DEBUG}.",
        ),
    ] = False,
    dev: Annotated[
        bool | None,
        typer.Option(
            "--dev/--no-dev",
            help=f"Work with a backend's development server at {ENV_DEV_URL} ({DEV_URL} by default), which "
            f"serves the API without /api, with the token in {ENV_DEV_TOKEN}. Overrides {ENV_DEV}.",
            show_default=False,
        ),
    ] = None,
    version: Annotated[
        bool,
        typer.Option("--version", "-v", callback=_show_version, is_eager=True, help="Show the versions and exit."),
    ] = False,
) -> None:
    overrides = Overrides(
        url=url,
        verify_ssl=verify_ssl,
        token_cache=False if no_token_cache else None,
        timeout=timeout,
        dev=dev,
    )
    state = State(overrides=overrides)
    _configure_logging(debug=debug or env_flag(state.environ, ENV_DEBUG, default=False))
    ctx.obj = state
    ctx.call_on_close(state.close)
    if ctx.invoked_subcommand != "upgrade" and UpdateNotice.wanted(state.environ, sys.stderr):
        notice = UpdateNotice(state.environ)
        notice.start()
        ctx.call_on_close(notice.finish)


class _StderrHandler(logging.Handler):
    """Writes to the current standard error, even when it is replaced after the handler is created."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            sys.stderr.write(self.format(record) + "\n")
        except Exception:
            self.handleError(record)


def _configure_logging(*, debug: bool) -> None:
    handler = _StderrHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s" if debug else "Warning: %(message)s"))
    for name in ("octoxlabs", "octoxlabs_cli"):
        logger = logging.getLogger(name)
        for existing in [h for h in logger.handlers if isinstance(h, _StderrHandler)]:
            logger.removeHandler(existing)
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG if debug else logging.WARNING)
        logger.propagate = False


PIPED_HELP_WIDTH = 120
"""The width of help that goes to a pipe or a file, where rich would use 80 columns and break the help's tables."""


def widen_piped_help() -> None:
    """Write help 120 columns wide when it goes to a program, such as an agent, unless a width is set."""
    if rich_utils.MAX_WIDTH is None and "COLUMNS" not in os.environ and not sys.stdout.isatty():
        rich_utils.MAX_WIDTH = PIPED_HELP_WIDTH


def main() -> None:
    """Run the CLI."""
    widen_piped_help()
    app()
