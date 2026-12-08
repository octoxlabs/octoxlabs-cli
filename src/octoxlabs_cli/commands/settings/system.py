"""``octoxlabs settings system`` and ``license``: the state of the installation, and what its license allows."""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs.models import License, SystemInfo

from octoxlabs_cli import prompts
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.output import Output, OutputFormat
from octoxlabs_cli.state import get_state

system_app = typer.Typer(
    name="system",
    help="The server's version and load, and the state of its Elasticsearch cluster.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
license_app = typer.Typer(
    name="license",
    help="The installation's license: what it allows and until when; install a new one.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)


def system_record(info: SystemInfo) -> dict[str, Any]:
    """The figures people look at first; JSON adds the server's full answer as ``details``."""
    return {
        "version": info.version,
        "hostname": info.hostname,
        "processor": info.processor,
        "uptime": format_duration(info.uptime) if info.uptime is not None else None,
        "cpu_count": info.cpu_count,
        "cpu_usage": info.cpu_usage,
        "memory_total": info.memory_total,
        "memory_usage": info.memory_usage,
        "disk_total": info.disk_total,
        "disk_usage": info.disk_usage,
        "disk_limit": info.disk_limit,
        "elasticsearch_status": info.elasticsearch_status,
    }


def license_record(license_: License) -> dict[str, Any]:
    """A license as the commands show it, without the license text or its key."""
    return {
        "license_type": license_.license_type,
        "is_active": license_.is_active,
        "starts_at": license_.starts_at,
        "ends_at": license_.ends_at,
        "remaining_days": license_.remaining_days,
        "company_count": license_.company_count,
        "modules": license_.modules,
    }


def format_duration(duration: timedelta) -> str:
    """A duration as ``3d 4h 5m``."""
    minutes = int(duration.total_seconds()) // 60
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    return " ".join(f"{value}{unit}" for value, unit in ((days, "d"), (hours, "h"), (minutes, "m")) if value) or "0m"


@system_app.command(
    "get",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings system get
  octoxlabs settings system get -o json

Usages are percents. The platform stops taking in data when the disk usage reaches the disk limit. JSON adds every
figure the server sends, per CPU core and Elasticsearch node, as details.
""",
)
def get_system(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the server's version and load, and its Elasticsearch cluster's state."""
    out = Output.choose(output)
    info = get_state(ctx).client.system.info()
    data = system_record(info)
    if out.format is not OutputFormat.TABLE:
        data["details"] = info.raw
    out.object(data)


@license_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings license get\n")
def get_license(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the license: its type, modules, and how long it lasts."""
    out = Output.choose(output)
    out.object(license_record(get_state(ctx).client.license.get()))


@license_app.command(
    "apply",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings license apply --file octox.license
  octoxlabs settings license apply < octox.license

The license is the text Octox Labs issues for this installation.
""",
)
def apply_license(
    ctx: typer.Context,
    file: Annotated[
        Path | None,
        typer.Option(
            "--file",
            "-f",
            exists=True,
            dir_okay=False,
            show_default=False,
            help="The file the license is in; standard input when left out.",
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Install a new license."""
    out = Output.choose(output)
    if file is not None:
        text = file.read_text(encoding="utf-8")
    elif prompts.can_prompt():
        raise typer.BadParameter("give the license with --file, or pipe it to standard input", param_hint="--file")
    else:
        text = sys.stdin.read()
    if not text.strip():
        raise typer.BadParameter("the license is empty", param_hint="--file")
    license_ = get_state(ctx).client.license.apply(text)
    ends = f", until {license_.ends_at:%Y-%m-%d}" if license_.ends_at else ""
    out.object(license_record(license_), summary=f"Installed the license{ends}")
