"""``octoxlabs connectors``: the services that run adapters and fetch their data.

Every installation has its own connector, which cannot be deleted; more can be added near the sources, such as in a
network the server cannot reach. A connector's token is a secret: it is never shown, and it is read from standard
input or a hidden prompt, never from the command line.
"""

from __future__ import annotations

from typing import Annotated, Any

import typer
from octoxlabs import UNSET, BadRequestError
from octoxlabs.models import Connector

from octoxlabs_cli import prompts
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="connectors",
    help="Connectors: the services that run adapters. List, add, change, test and delete them.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

COLUMNS = (
    Column("id", "ID"),
    Column("name", "Name"),
    Column("url", "URL"),
    Column("connections", "Connections"),
    Column("last_check", "Last check"),
    Column("proxy", "Proxy"),
    Column("built_in", "Built in"),
)
ConnectorArgument = Annotated[int, typer.Argument(metavar="ID", help="The connector's id.")]
TokenOption = Annotated[
    bool,
    typer.Option(
        "--token-stdin",
        help="Read the connector's token from standard input; at a terminal, ask for it without showing it.",
    ),
]
ProxyPasswordOption = Annotated[
    bool,
    typer.Option(
        "--proxy-password-stdin",
        help="Read the proxy's password from standard input; at a terminal, ask for it without showing it.",
    ),
]


def record(connector: Connector) -> dict[str, Any]:
    """A connector as the commands show it: never with its token."""
    return {
        "id": connector.id,
        "name": connector.name,
        "url": connector.url,
        "connections": connector.connection_count,
        "last_check": None if connector.last_check is None else ("passed" if connector.last_check else "failed"),
        "proxy": connector.https_proxy,
        "proxy_username": connector.https_proxy_username,
        "proxy_password_set": connector.has_proxy_password,
        "built_in": connector.constant,
    }


@app.command(
    "list",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs connectors list\n  octoxlabs connectors list --search dmz -o json\n",
)
def list_connectors(
    ctx: typer.Context,
    search: Annotated[
        str | None, typer.Option("--search", "-s", show_default=False, help="Only connectors whose name has this.")
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List connectors, the ones with the most connections first."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    connectors = get_state(ctx).client.connectors
    listing = Listing(lambda page, size: connectors.list(search=search, page=page, size=size), window)
    shown = out.rows((record(connector) for connector in listing), COLUMNS)
    mention_more(out, listing.total, shown, "connectors", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs connectors get 2\n")
def get_connector(ctx: typer.Context, connector_id: ConnectorArgument, output: OutputOption = None) -> None:
    """Show a connector."""
    out = Output.choose(output)
    out.object(record(get_state(ctx).client.connectors.get(connector_id)))


def _secrets(token: bool, proxy_password: bool) -> tuple[str | None, str | None]:
    if token and proxy_password and not prompts.can_prompt():
        raise typer.BadParameter(
            "standard input holds one secret: change the token and the proxy password one at a time",
            param_hint="--proxy-password-stdin",
        )
    return (
        prompts.read_secret("Token", option="--token-stdin") if token else None,
        prompts.read_secret("Proxy password", option="--proxy-password-stdin") if proxy_password else None,
    )


@app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs connectors create --name dmz --url https://connector.dmz.example.com --token-stdin
  printf '%s' "$CONNECTOR_TOKEN" | octoxlabs connectors create --name dmz --url https://... --token-stdin
""",
)
def create_connector(
    ctx: typer.Context,
    name: Annotated[str, typer.Option("--name", "-n", help="A name for the connector.")],
    url: Annotated[str, typer.Option("--url", help="The address the connector serves on.")],
    token_stdin: Annotated[
        bool,
        typer.Option(
            "--token-stdin",
            help="Read the token the connector was set up with from standard input; at a terminal, ask for it.",
        ),
    ] = False,
    proxy: Annotated[
        str | None, typer.Option(metavar="URL", show_default=False, help="A proxy to reach the connector through.")
    ] = None,
    proxy_username: Annotated[str | None, typer.Option(show_default=False, help="The proxy's user name.")] = None,
    proxy_password_stdin: ProxyPasswordOption = False,
    output: OutputOption = None,
) -> None:
    """Add a connector."""
    out = Output.choose(output)
    if not token_stdin:
        raise typer.BadParameter("a connector needs its token", param_hint="--token-stdin")
    token, proxy_password = _secrets(token_stdin, proxy_password_stdin)
    connector = get_state(ctx).client.connectors.create(
        name=name,
        url=url,
        token=token or "",
        https_proxy=proxy,
        https_proxy_username=proxy_username,
        https_proxy_password=proxy_password,
    )
    out.object(record(connector))
    out.message(f"Added connector {connector.id}. Check it with: octoxlabs connectors test {connector.id}")


@app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs connectors update 2 --name dmz-2
  octoxlabs connectors update 2 --token-stdin
  octoxlabs connectors update 2 --proxy http://proxy:3128 --proxy-username octox --proxy-password-stdin
  octoxlabs connectors update 2 --no-proxy
""",
)
def update_connector(
    ctx: typer.Context,
    connector_id: ConnectorArgument,
    name: Annotated[str | None, typer.Option("--name", "-n", show_default=False, help="A new name.")] = None,
    url: Annotated[str | None, typer.Option(show_default=False, help="A new address.")] = None,
    token_stdin: TokenOption = False,
    proxy: Annotated[
        str | None, typer.Option(metavar="URL", show_default=False, help="A proxy to reach the connector through.")
    ] = None,
    proxy_username: Annotated[str | None, typer.Option(show_default=False, help="The proxy's user name.")] = None,
    proxy_password_stdin: ProxyPasswordOption = False,
    no_proxy: Annotated[
        bool, typer.Option("--no-proxy", help="Reach the connector directly: remove the proxy and its credentials.")
    ] = False,
    output: OutputOption = None,
) -> None:
    """Change a connector. Only what is given changes."""
    out = Output.choose(output)
    if no_proxy and (proxy or proxy_username or proxy_password_stdin):
        raise typer.BadParameter("--no-proxy removes the proxy; give no proxy settings with it", param_hint="--proxy")
    token, proxy_password = _secrets(token_stdin, proxy_password_stdin)
    changes: dict[str, Any] = {
        "https_proxy": proxy if proxy is not None else UNSET,
        "https_proxy_username": proxy_username if proxy_username is not None else UNSET,
        "https_proxy_password": proxy_password if proxy_password is not None else UNSET,
    }
    if no_proxy:
        changes = dict.fromkeys(changes)
    if name is None and url is None and token is None and all(value is UNSET for value in changes.values()):
        raise typer.BadParameter("give at least one thing to change, such as --name or --url")
    connector = get_state(ctx).client.connectors.update(connector_id, name=name, url=url, token=token, **changes)
    out.object(record(connector))


@app.command("test", epilog="[bold]Examples[/bold]\n\n  octoxlabs connectors test 2\n")
def check_connector(ctx: typer.Context, connector_id: ConnectorArgument, output: OutputOption = None) -> None:
    """Check that a connector answers. Exit code 8 when it cannot be reached or refuses the token."""
    out = Output.choose(output)
    try:
        answer = get_state(ctx).client.connectors.test(connector_id)
    except BadRequestError as error:
        raise CLIError(
            f"Connector {connector_id} did not answer: {error.message}",
            exit_code=ExitCode.BAD_REQUEST,
            hint=f"Check its address and token with: octoxlabs connectors get {connector_id}",
        ) from error
    out.object({"id": connector_id, "ok": True, "answer": answer}, summary=f"Connector {connector_id} answered")


@app.command(
    "delete",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs connectors delete 3\n  octoxlabs connectors delete 3 --yes\n\n"
    "The installation's own connector cannot be deleted. Move a connector's connections to another one first.\n",
)
def delete_connector(
    ctx: typer.Context,
    connector_id: ConnectorArgument,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete a connector."""
    out = Output.choose(output)
    connectors = get_state(ctx).client.connectors
    connector = connectors.get(connector_id)
    if connector.constant:
        raise CLIError(
            f"Connector {connector.id} ({connector.name}) is the installation's own and cannot be deleted",
            exit_code=ExitCode.BAD_REQUEST,
        )
    in_use = f", which runs {connector.connection_count} connections" if connector.connection_count else ""
    prompts.confirm(
        f"Delete the connector {connector.id} ({connector.name}){in_use}?", yes=yes, action="Deleting a connector"
    )
    connectors.delete(connector.id)
    out.object({"deleted": [connector.id]}, summary=f"Deleted {connector.id}")
