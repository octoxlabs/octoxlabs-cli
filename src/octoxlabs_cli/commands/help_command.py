"""``octoxlabs help``: the help of the CLI or of a command, as ``--help`` shows it."""

from __future__ import annotations

from typing import Annotated

import typer
from typer.core import TyperGroup

from octoxlabs_cli.errors import CLIError, ExitCode

EPILOG = """[bold]Examples[/bold]

  octoxlabs help
  octoxlabs help devices
  octoxlabs help devices search

The same as --help after the command, as in: octoxlabs devices search --help
"""


def help_(
    ctx: typer.Context,
    command: Annotated[
        list[str] | None,
        typer.Argument(metavar="[COMMAND]...", show_default=False, help="The command, such as devices search."),
    ] = None,
) -> None:
    """Show the help of the CLI, or of a command."""
    current = ctx.find_root()
    for depth, name in enumerate(command or ()):
        group = current.command
        found = group.get_command(current, name) if isinstance(group, TyperGroup) else None
        if found is None:
            path = " ".join(["octoxlabs", *(command or [])[:depth]])
            raise CLIError(
                f"{path} has no command {name!r}",
                exit_code=ExitCode.USAGE,
                hint=f"List its commands with: {path} --help",
            )
        current = found.make_context(name, [], parent=current, resilient_parsing=True)
    # As --help does: Typer writes rich help itself and returns no text, then a line ends it.
    typer.echo(current.command.get_help(current))
