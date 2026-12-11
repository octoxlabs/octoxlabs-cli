"""``octoxlabs adapters`` and ``octoxlabs connections``: the integrations assets come from, and their connections.

An adapter is an integration, such as Active Directory or AWS; a connection is one configured account of it, with
its settings. Settings are checked against the adapter's options before anything is sent, since the server stores
whatever it is given.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs, WaitTimeoutError
from octoxlabs.models import Adapter, AdapterOption, AdapterStatus, Connection, ConnectionTest, ConnectionTestJob

from octoxlabs_cli import prompts
from octoxlabs_cli.commands._options import IntervalOption, OutputOption, WaitTimeoutOption
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import (
    AllOption,
    LimitOption,
    Listing,
    PageOption,
    choose_window,
    in_memory,
    mention_more,
)
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.state import get_state

adapters_app = typer.Typer(
    name="adapters",
    help="Adapters: the integrations assets are fetched from, and the settings their connections take.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
connections_app = typer.Typer(
    name="connections",
    help="Connections: the configured accounts of adapters. List, create, change, test and delete them.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

AdapterArgument = Annotated[str, typer.Argument(metavar="ADAPTER", help="The adapter's slug, name or id.")]
ConnectionArgument = Annotated[int, typer.Argument(metavar="ID", help="The connection's id.")]
YesOption = Annotated[bool, typer.Option("--yes", "-y", help="Go on without asking first.")]

# -- Adapters -----------------------------------------------------------------------------------------------------

STATUS_NAMES = {
    AdapterStatus.DONE: "ok",
    AdapterStatus.WARNING: "warning",
    AdapterStatus.ERROR: "error",
    AdapterStatus.NONE: "not configured",
}


class State(StrEnum):
    """An adapter's state, as ``--status`` takes it: how its connections fared in the last discovery."""

    OK = "ok"
    WARNING = "warning"
    ERROR = "error"
    NOT_CONFIGURED = "not-configured"


STATES = {
    State.OK: AdapterStatus.DONE,
    State.WARNING: AdapterStatus.WARNING,
    State.ERROR: AdapterStatus.ERROR,
    State.NOT_CONFIGURED: AdapterStatus.NONE,
}
ADAPTER_COLUMNS = (
    Column("id", "ID"),
    Column("slug", "Slug"),
    Column("name", "Name"),
    Column("status", "Status"),
    Column("connections", "Connections"),
    Column("categories", "Inventories"),
)
OPTION_COLUMNS = (
    Column("name", "Setting"),
    Column("label", "Label"),
    Column("type", "Type"),
    Column("required", "Required"),
    Column("secret", "Secret"),
    Column("default", "Default"),
    Column("choices", "Choices"),
    Column("advanced", "Advanced"),
)


def adapter_record(adapter: Adapter) -> dict[str, Any]:
    return {
        "id": adapter.id,
        "slug": adapter.slug,
        "name": adapter.name,
        "status": STATUS_NAMES.get(adapter.status, adapter.status.name.lower()),
        "connections": adapter.connection_count,
        "categories": adapter.categories,
        "groups": adapter.groups,
        "beta": adapter.beta,
        "description": adapter.description,
        "mappings": adapter.mappings,
    }


def option_record(option: AdapterOption) -> dict[str, Any]:
    return {
        "name": option.name,
        "label": option.label,
        "type": option.type,
        "required": option.required,
        "secret": option.sensitive,
        "default": option.default,
        "choices": option.choices,
        "advanced": option.advanced,
    }


@adapters_app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs adapters list --configured
  octoxlabs adapters list --search aws
  octoxlabs adapters list --group EDR --all -o json
  octoxlabs adapters list --status error
  octoxlabs adapters list --mapping OS.IsWindowsServer --category device --category vulnerability
  octoxlabs adapters list --mapping device:Hostname --mapping user:Email --configured

--category and --mapping need every one given, --group any of them. Mappings are the fields an adapter fills,
as the inventories name them; JSON lists them for each adapter.

Start a discovery of only some adapters with: octoxlabs discoveries start --adapter aws-ec2 --adapter wmi
""",
)
def list_adapters(
    ctx: typer.Context,
    search: Annotated[
        str | None,
        typer.Option("--search", "-s", show_default=False, help="Only adapters whose name, slug or group has this."),
    ] = None,
    group: Annotated[
        list[str] | None,
        typer.Option("--group", metavar="GROUP", show_default=False, help="Only adapters in this group; repeatable."),
    ] = None,
    category: Annotated[
        list[str] | None,
        typer.Option(
            "--category",
            metavar="INVENTORY",
            show_default=False,
            help="Only adapters that fetch this inventory, such as device; repeat it to need all of them.",
        ),
    ] = None,
    mapping: Annotated[
        list[str] | None,
        typer.Option(
            "--mapping",
            metavar="[INVENTORY:]FIELD",
            show_default=False,
            help="Only adapters that fill this field, such as OS.Type, in any inventory or in the one given, such as "
            "device:OS.Type; repeat it to need all of them. Case is ignored.",
        ),
    ] = None,
    configured: Annotated[
        bool | None,
        typer.Option(
            "--configured/--not-configured",
            show_default=False,
            help="Only adapters with connections, or only adapters without.",
        ),
    ] = None,
    status: Annotated[
        State | None,
        typer.Option(
            "--status",
            show_default=False,
            help="Only adapters in this state after the last discovery.",
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List adapters, by name, inventory, mapping, group and state."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    if status is not None and configured is not None:
        raise typer.BadParameter(
            "use either --status or --configured/--not-configured, not both", param_hint="--status"
        )
    fields = [_parse_mapping(value) for value in mapping or ()]
    adapters = get_state(ctx).client.adapters
    filters: dict[str, Any] = {
        "search": search,
        "status": None if status is None else STATES[status],
        "groups": group,
        "categories": category,
        "configured": configured,
    }
    if fields:
        # The server cannot filter on mappings: read every adapter the other filters let through, then pick.
        found = [adapter for adapter in adapters.iter(**filters) if all(adapter.fills(f, kind) for kind, f in fields)]
        listing = Listing(in_memory(found), window)
    else:
        listing = Listing(lambda page, size: adapters.list(**filters, page=page, size=size), window)
    shown = out.rows((adapter_record(adapter) for adapter in listing), ADAPTER_COLUMNS)
    mention_more(out, listing.total, shown, "adapters", window)
    if fields and not shown and listing.total == 0:
        out.message(
            "No adapter fills every field given. Field names are the inventories' own, such as OS.Type; "
            "see them with: octoxlabs devices fields"
        )


def _parse_mapping(value: str) -> tuple[str | None, str]:
    """``device:OS.Type`` as the inventory and the field; ``OS.Type`` as a field of any inventory."""
    kind, separator, name = value.rpartition(":")
    if not name.strip() or (separator and not kind.strip()):
        raise typer.BadParameter(f"{value!r} names no field; give FIELD or INVENTORY:FIELD", param_hint="--mapping")
    return (kind.strip() or None), name.strip()


@adapters_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs adapters get active-directory\n")
def get_adapter(ctx: typer.Context, adapter: AdapterArgument, output: OutputOption = None) -> None:
    """Show an adapter."""
    out = Output.choose(output)
    out.object(adapter_record(lookup.adapter(get_state(ctx).client, adapter)))


@adapters_app.command(
    "options",
    epilog="""[bold]Examples[/bold]

  octoxlabs adapters options aws
  octoxlabs adapters options active-directory -o json

These are the settings "connections create" and "connections update" take with --option NAME=VALUE.
Secret settings are given with --secret NAME, and file settings with --option-file NAME=PATH.
""",
)
def adapter_options(ctx: typer.Context, adapter: AdapterArgument, output: OutputOption = None) -> None:
    """Show the settings an adapter's connections take: their types, which are required, and which are secret."""
    out = Output.choose(output)
    client = get_state(ctx).client
    found = lookup.adapter(client, adapter)
    out.rows((option_record(option) for option in client.adapters.options(found.id)), OPTION_COLUMNS)


# -- Connections --------------------------------------------------------------------------------------------------

CONNECTION_COLUMNS = (
    Column("id", "ID"),
    Column("name", "Name"),
    Column("adapter", "Adapter"),
    Column("connector", "Connector"),
    Column("enabled", "Enabled"),
    Column("last_test", "Last test"),
)
TEST_COLUMNS = (
    Column("connection_id", "ID"),
    Column("connection", "Connection"),
    Column("adapter", "Adapter"),
    Column("ok", "Passed"),
    Column("status_code", "Status"),
    Column("message", "Message"),
)


def _last_test(status: bool | None) -> str | None:
    return None if status is None else ("passed" if status else "failed")


def connection_record(connection: Connection) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": connection.id,
        "name": connection.name,
        "description": connection.description,
        "adapter": connection.adapter_slug or connection.adapter_name,
        "adapter_id": connection.adapter_id,
        "connector": connection.connector_name,
        "connector_id": connection.connector_id,
        "enabled": connection.enabled,
        "last_test": _last_test(connection.status),
        "created_at": connection.created_at,
    }
    if connection.options:
        data["settings"] = {option.name: option.value for option in connection.options}
    return data


def _show_connection(out: Output, connection: Connection, *, summary: str | None = None) -> None:
    data = connection_record(connection)
    if out.format is OutputFormat.TABLE and summary is None:
        # A table shows one setting a row, as the web interface's form does.
        data = {key: value for key, value in data.items() if key != "settings"} | {
            f"setting {name}": value for name, value in data.get("settings", {}).items()
        }
    out.object(data, summary=summary)


@connections_app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs connections list
  octoxlabs connections list --adapter aws --enabled
  octoxlabs connections list --failing --all -o json
""",
)
def list_connections(
    ctx: typer.Context,
    adapter: Annotated[
        str | None,
        typer.Option(
            "--adapter", "-a", metavar="ADAPTER", show_default=False, help="Only this adapter's connections."
        ),
    ] = None,
    connector: Annotated[
        int | None,
        typer.Option(
            "--connector", metavar="ID", show_default=False, help="Only the connections this connector runs."
        ),
    ] = None,
    search: Annotated[
        str | None,
        typer.Option("--search", "-s", show_default=False, help="Only connections whose name or adapter has this."),
    ] = None,
    enabled: Annotated[
        bool | None,
        typer.Option("--enabled/--disabled", show_default=False, help="Only enabled, or only disabled, connections."),
    ] = None,
    passing: Annotated[
        bool | None,
        typer.Option(
            "--passing/--failing",
            show_default=False,
            help="Only connections whose last test passed, or only the ones whose last test failed.",
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List connections, by adapter."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client
    adapter_id = lookup.adapter(client, adapter).id if adapter else None
    listing = Listing(
        lambda page, size: client.connections.list(
            adapter_id=adapter_id,
            connector_id=connector,
            search=search,
            enabled=enabled,
            passing=passing,
            page=page,
            size=size,
        ),
        window,
    )
    shown = out.rows((connection_record(connection) for connection in listing), CONNECTION_COLUMNS)
    mention_more(out, listing.total, shown, "connections", window)


@connections_app.command(
    "get",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs connections get 13\n\nSecrets that are set read as **********.\n",
)
def get_connection(ctx: typer.Context, connection_id: ConnectionArgument, output: OutputOption = None) -> None:
    """Show a connection and its settings."""
    out = Output.choose(output)
    _show_connection(out, get_state(ctx).client.connections.get(connection_id))


OptionOption = Annotated[
    list[str] | None,
    typer.Option(
        "--option",
        metavar="NAME=VALUE",
        show_default=False,
        help="A setting; repeatable. Lists are comma-separated, booleans true or false.",
    ),
]
SecretOption = Annotated[
    list[str] | None,
    typer.Option(
        "--secret",
        metavar="NAME",
        show_default=False,
        help="A secret setting, asked for without showing it at a terminal, else read from standard input; "
        "repeatable at a terminal.",
    ),
]
OptionFileOption = Annotated[
    list[str] | None,
    typer.Option(
        "--option-file",
        metavar="NAME=PATH",
        show_default=False,
        help="A setting read from a file, such as a keytab or a certificate; repeatable.",
    ),
]
OptionsFileOption = Annotated[
    str | None,
    typer.Option(
        "--options-file",
        metavar="FILE",
        show_default=False,
        help="Settings as a JSON object of names and values, secrets included; - reads it from standard input.",
    ),
]
ConnectorOption = Annotated[
    int | None,
    typer.Option("--connector", metavar="ID", show_default=False, help="The connector that runs the connection."),
]


@connections_app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs connections create --adapter active-directory --name dc01 \\
      --option dc_name=dc01.example.com --option user=svc_octox --secret password
  printf '%s' "$API_KEY" | octoxlabs connections create -a crowdstrike --name cs --option client_id=abc --secret secret
  octoxlabs connections create -a aws --name prod --options-file aws.json --disabled

The settings an adapter takes, and which are required, are listed by: octoxlabs adapters options ADAPTER
""",
)
def create_connection(
    ctx: typer.Context,
    adapter: Annotated[str, typer.Option("--adapter", "-a", metavar="ADAPTER", help="The adapter's slug or id.")],
    name: Annotated[str, typer.Option("--name", "-n", help="A name for the connection.")],
    description: Annotated[str | None, typer.Option(show_default=False, help="A description.")] = None,
    option: OptionOption = None,
    secret: SecretOption = None,
    option_file: OptionFileOption = None,
    options_file: OptionsFileOption = None,
    connector: ConnectorOption = None,
    enabled: Annotated[
        bool, typer.Option("--enabled/--disabled", help="Whether discoveries fetch the connection.")
    ] = True,
    output: OutputOption = None,
) -> None:
    """Create a connection of an adapter."""
    out = Output.choose(output)
    client = get_state(ctx).client
    found = lookup.adapter(client, adapter)
    settings = _settings(client, found.id, option, secret, option_file, options_file)
    try:
        connection = client.connections.create(
            adapter_id=found.id,
            name=name,
            options=settings,
            description=description,
            connector_id=connector,
            enabled=enabled,
        )
    except ValueError as error:
        raise _settings_error(error, found.slug) from None
    _show_connection(out, connection)
    out.message(f"Created connection {connection.id}. Test it with: octoxlabs connections test {connection.id}")


@connections_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs connections update 13 --name dc02
  octoxlabs connections update 13 --option page_size=500 --clear-option proxy
  octoxlabs connections update 13 --option dc_name=dc02.example.com --secret password

Only what is given changes; the other settings keep their values. Changing a host setting, such as host or url,
sends the connection's secrets there, so its secrets must be given again with --secret.
""",
)
def update_connection(
    ctx: typer.Context,
    connection_id: ConnectionArgument,
    name: Annotated[str | None, typer.Option("--name", "-n", show_default=False, help="A new name.")] = None,
    description: Annotated[str | None, typer.Option(show_default=False, help="A new description.")] = None,
    option: OptionOption = None,
    secret: SecretOption = None,
    option_file: OptionFileOption = None,
    options_file: OptionsFileOption = None,
    clear_option: Annotated[
        list[str] | None,
        typer.Option("--clear-option", metavar="NAME", show_default=False, help="Empty a setting; repeatable."),
    ] = None,
    connector: ConnectorOption = None,
    enabled: Annotated[
        bool | None,
        typer.Option("--enabled/--disabled", show_default=False, help="Whether discoveries fetch the connection."),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change a connection: its name, description, connector, whether it is enabled, and its settings."""
    out = Output.choose(output)
    client = get_state(ctx).client
    needs_schema = bool(option_file)
    adapter_id = client.connections.get(connection_id).adapter_id if needs_schema else 0
    settings = _settings(client, adapter_id, option, secret, option_file, options_file)
    for setting in clear_option or []:
        if setting in settings:
            raise typer.BadParameter(f"{setting} is both set and cleared", param_hint="--clear-option")
        settings[setting] = None
    if not settings and name is None and description is None and connector is None and enabled is None:
        raise typer.BadParameter("give at least one thing to change, such as --name or --option")
    try:
        connection = client.connections.update(
            connection_id,
            name=name,
            description=description,
            enabled=enabled,
            connector_id=connector,
            options=settings or None,
        )
    except ValueError as error:
        raise _settings_error(error, None) from None
    _show_connection(out, connection)


def _settings_error(error: ValueError, adapter: str | None) -> CLIError:
    """A setting the SDK refused before sending it: a wrong name or type, or a host moved without its secrets."""
    return CLIError(
        str(error),
        exit_code=ExitCode.USAGE,
        hint=f"See the settings it takes with: octoxlabs adapters options {adapter or 'ADAPTER'}",
    )


def _settings(
    client: OctoxLabs,
    adapter_id: int,
    options: list[str] | None,
    secrets: list[str] | None,
    files: list[str] | None,
    options_file: str | None,
) -> dict[str, Any]:
    """The settings given on the command line, by name. The SDK checks them against the adapter's options."""
    settings: dict[str, Any] = {}
    if options_file is not None:
        settings.update(_read_options_file(options_file))
    for item in options or []:
        key, value = _pair(item, "--option")
        settings[key] = value
    if files:
        schema = {option.name: option for option in client.adapters.options(adapter_id)}
        for item in files:
            key, path = _pair(item, "--option-file")
            settings[key] = _file_value(schema.get(key), Path(path))
    names = list(dict.fromkeys(secrets or []))
    if names and not prompts.can_prompt() and (len(names) > 1 or options_file == "-"):
        raise typer.BadParameter(
            "standard input holds one secret; give the others in --options-file",
            param_hint="--secret",
        )
    for secret_name in names:
        settings[secret_name] = prompts.read_secret(f"Value of {secret_name}", option="--secret")
    return settings


def _pair(item: str, option: str) -> tuple[str, str]:
    key, separator, value = item.partition("=")
    if not separator or not key.strip():
        raise typer.BadParameter(f"{item!r} is not NAME=VALUE", param_hint=option)
    return key.strip(), value


def _read_options_file(name: str) -> dict[str, Any]:
    text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as error:
        raise typer.BadParameter(f"the file is not JSON: {error}", param_hint="--options-file") from None
    if not isinstance(data, dict):
        raise typer.BadParameter("the file holds a JSON object of names and values", param_hint="--options-file")
    return data


def _file_value(option: AdapterOption | None, path: Path) -> str:
    """A file setting as the web interface sends it, a data URL of the file; any other setting gets the text."""
    content = path.read_bytes()
    if option is not None and option.type == "file":
        media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return f"data:{media_type};base64,{base64.b64encode(content).decode()}"
    return content.decode("utf-8")


@connections_app.command(
    "test",
    epilog="""[bold]Examples[/bold]

  octoxlabs connections test 13
  octoxlabs connections test 13 14 15 --wait
  octoxlabs connections test --adapter aws --enabled --wait
  octoxlabs connections test --all --wait -o json

A single connection is tested right away. More are tested in the background: --wait waits for them, or follow
the job with "octoxlabs connections test-job JOB". Exit code 11 when a test fails.
""",
)
def run_connection_tests(
    ctx: typer.Context,
    connection_ids: Annotated[
        list[int] | None, typer.Argument(metavar="[ID]...", show_default=False, help="The connections to test.")
    ] = None,
    adapter: Annotated[
        list[str] | None,
        typer.Option("--adapter", "-a", metavar="ADAPTER", show_default=False, help="This adapter's connections."),
    ] = None,
    enabled_only: Annotated[
        bool,
        typer.Option("--enabled", help="Only enabled connections: of --adapter, or every enabled one without it."),
    ] = False,
    test_all: Annotated[bool, typer.Option("--all", help="Every enabled connection.")] = False,
    wait: Annotated[bool, typer.Option("--wait", help="Wait for a test of many connections to finish.")] = False,
    interval: IntervalOption = 2,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Test whether connections reach their sources, with their saved settings."""
    out = Output.choose(output)
    if connection_ids and (adapter or enabled_only or test_all):
        raise typer.BadParameter("give connection ids, or --adapter/--enabled/--all, not both")
    if not connection_ids and not adapter and not enabled_only and not test_all:
        raise typer.BadParameter("give connection ids, --adapter or --all")
    client = get_state(ctx).client
    if connection_ids and len(connection_ids) == 1:
        _report_test(out, client.connections.test(connection_ids[0]))
        return
    slugs = [lookup.adapter(client, value).slug for value in adapter or []]
    job = client.connections.test_many(connection_ids, adapter_slugs=slugs, enabled_only=enabled_only or test_all)
    if not wait:
        out.object({"job_id": job.id, "status": job.status}, summary=f"Started connection test {job.id}")
        out.message(f"Follow it with: octoxlabs connections test-job {job.id} --wait")
        return
    _wait_job(out, client, job.id, interval=interval, timeout=wait_timeout)


@connections_app.command(
    "test-job",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs connections test-job 3f2a... --wait\n\n"
    "The server keeps a job for an hour after it finishes.\n",
)
def show_test_job(
    ctx: typer.Context,
    job_id: Annotated[str, typer.Argument(metavar="JOB", help="The job's id, as connections test printed it.")],
    wait: Annotated[bool, typer.Option("--wait", help="Wait for the job to finish.")] = False,
    interval: IntervalOption = 2,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Show a test of many connections: how far it is, and the result of each connection."""
    out = Output.choose(output)
    client = get_state(ctx).client
    if wait:
        _wait_job(out, client, job_id, interval=interval, timeout=wait_timeout)
        return
    job = client.connections.test_job(job_id)
    _report_job(out, job)


def _wait_job(out: Output, client: OctoxLabs, job_id: str, *, interval: float, timeout: float | None) -> None:
    with out.progress(f"Connection test {job_id}: waiting") as progress:
        try:
            job = client.connections.wait_test_job(
                job_id,
                interval=interval,
                timeout=timeout,
                on_update=lambda current: progress.update(
                    f"Connection test: {current.processed} of {current.total} tested"
                ),
            )
        except WaitTimeoutError as error:
            raise CLIError(
                str(error),
                exit_code=ExitCode.WAIT_TIMEOUT,
                hint=f"It goes on on the server. Wait again with: octoxlabs connections test-job {job_id} --wait",
            ) from error
    _report_job(out, job)


def result_record(result: ConnectionTest) -> dict[str, Any]:
    return {
        "connection_id": result.connection_id,
        "connection": result.connection_name,
        "adapter": result.adapter_name,
        "ok": result.ok,
        "status_code": result.status_code,
        "error": result.error,
        "message": result.message,
    }


def _report_test(out: Output, result: ConnectionTest) -> None:
    data = result_record(result) | {"data": result.data}
    summary = None
    if out.format is OutputFormat.TABLE:
        summary = f"Connection {result.connection_id}: {'passed' if result.ok else 'failed'}"
        if result.status_code is not None:
            summary += f" (status {result.status_code})"
        if result.message:
            summary += f": {result.message}"
    out.object(data, summary=summary)
    if not result.ok:
        raise CLIError(
            f"The test of connection {result.connection_id} failed",
            exit_code=ExitCode.JOB_FAILED,
            hint=f"Check its settings with: octoxlabs connections get {result.connection_id}",
        )


def _report_job(out: Output, job: ConnectionTestJob) -> None:
    if not job.is_finished:
        out.object(
            {"job_id": job.id, "status": job.status, "total": job.total, "processed": job.processed},
            summary=f"Connection test {job.id}: {job.processed} of {job.total} tested",
        )
        return
    out.rows((result_record(result) for result in job.results), TEST_COLUMNS)
    if job.status == "failed":
        raise CLIError(
            f"Connection test {job.id} failed: {job.error or 'the server gave no reason'}",
            exit_code=ExitCode.JOB_FAILED,
        )
    out.message(f"{job.successful} passed, {job.failed} failed, of {job.total} connections")
    if job.failed:
        raise CLIError(f"{job.failed} of {job.total} connections failed their test", exit_code=ExitCode.JOB_FAILED)


def _set_enabled(
    ctx: typer.Context,
    connection_ids: list[int] | None,
    adapter: str | None,
    every: bool,
    yes: bool,
    output: OutputOption,
    *,
    enabled: bool,
) -> None:
    out = Output.choose(output)
    verb = "Enabled" if enabled else "Disabled"
    given = sum((bool(connection_ids), adapter is not None, every))
    if given != 1:
        raise typer.BadParameter("give connection ids, --adapter or --all")
    client = get_state(ctx).client
    if connection_ids:
        for connection_id in dict.fromkeys(connection_ids):
            client.connections.update(connection_id, enabled=enabled)
        ids = list(dict.fromkeys(connection_ids))
        out.object({"enabled": enabled, "connections": ids}, summary=f"{verb} {', '.join(map(str, ids))}")
        return
    if adapter is not None:
        found = lookup.adapter(client, adapter)
        client.connections.set_enabled(enabled, adapter_id=found.id)
        out.object({"enabled": enabled, "adapter": found.slug}, summary=f"{verb} every connection of {found.slug}")
        return
    prompts.confirm(
        f"{'Enable' if enabled else 'Disable'} every connection of every adapter?",
        yes=yes,
        action=f"{'Enabling' if enabled else 'Disabling'} every connection",
    )
    client.connections.set_enabled(enabled, all_connections=True)
    out.object({"enabled": enabled, "all": True}, summary=f"{verb} every connection")


EnableIds = Annotated[
    list[int] | None, typer.Argument(metavar="[ID]...", show_default=False, help="The connections' ids.")
]
EnableAdapter = Annotated[
    str | None,
    typer.Option("--adapter", "-a", metavar="ADAPTER", show_default=False, help="Every connection of this adapter."),
]
EnableAll = Annotated[bool, typer.Option("--all", help="Every connection of every adapter; asks first.")]


@connections_app.command(
    "enable",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs connections enable 13 14\n"
    "  octoxlabs connections enable --adapter aws\n",
)
def enable_connections(
    ctx: typer.Context,
    connection_ids: EnableIds = None,
    adapter: EnableAdapter = None,
    every: EnableAll = False,
    yes: YesOption = False,
    output: OutputOption = None,
) -> None:
    """Enable connections, so that discoveries fetch them."""
    _set_enabled(ctx, connection_ids, adapter, every, yes, output, enabled=True)


@connections_app.command(
    "disable",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs connections disable 13\n"
    "  octoxlabs connections disable --adapter aws\n",
)
def disable_connections(
    ctx: typer.Context,
    connection_ids: EnableIds = None,
    adapter: EnableAdapter = None,
    every: EnableAll = False,
    yes: YesOption = False,
    output: OutputOption = None,
) -> None:
    """Disable connections: discoveries skip them, and their settings are kept."""
    _set_enabled(ctx, connection_ids, adapter, every, yes, output, enabled=False)


@connections_app.command(
    "delete",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs connections delete 13\n  octoxlabs connections delete 13 14 --yes\n",
)
def delete_connections(
    ctx: typer.Context,
    connection_ids: Annotated[list[int], typer.Argument(metavar="ID", help="The connections' ids.")],
    yes: YesOption = False,
    output: OutputOption = None,
) -> None:
    """Delete connections."""
    out = Output.choose(output)
    connections = get_state(ctx).client.connections
    found = [connections.get(connection_id) for connection_id in dict.fromkeys(connection_ids)]
    described = "; ".join(f"{item.id} ({item.name}, {item.adapter_slug or item.adapter_name})" for item in found)
    prompts.confirm(
        f"Delete the connection{'s' if len(found) > 1 else ''} {described}?", yes=yes, action="Deleting connections"
    )
    for item in found:
        connections.delete(item.id)
    ids = [item.id for item in found]
    out.object({"deleted": ids}, summary=f"Deleted {', '.join(map(str, ids))}")
