"""``octoxlabs doctor``: find what keeps the CLI from working with the instance."""

from __future__ import annotations

from typing import Final

import typer
from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.doctor import TITLES, Check, Doctor, Status, exit_code
from octoxlabs_cli.errors import ExitCode
from octoxlabs_cli.output import Output
from octoxlabs_cli.state import get_state

EPILOG = """[bold]Examples[/bold]

  octoxlabs doctor
  octoxlabs doctor -o json

Checks the settings, the network, TLS, the API, the API token, the user, the server, the
clocks and the CLI, in this order. A step that needs a failed one is skipped. The exit code
is that of the first failed step, such as 3 for the settings, 4 for the network or TLS and 5
for the token; warnings leave it 0. The API token is exchanged afresh, not read from the
token cache. In scripts, octoxlabs ping is the quicker check.
"""

_MARKS: Final = {
    Status.OK: ("✓", "green"),
    Status.WARNING: ("!", "yellow"),
    Status.FAILED: ("✗", "red"),
    Status.SKIPPED: ("-", "dim"),
}


def doctor(ctx: typer.Context, output: OutputOption = None) -> None:
    """Check each step between this machine and the instance, and say how to fix what fails."""
    out = Output.choose(output)
    with out.progress("Checking…") as progress:
        checks = Doctor(get_state(ctx)).run(progress.update)
    code = exit_code(checks)
    out.object({"ok": code is ExitCode.OK, "checks": [check.record() for check in checks]}, view=_view(checks))
    if code is not ExitCode.OK:
        raise typer.Exit(code)


def _view(checks: list[Check]) -> RenderableType:
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(no_wrap=True)
    table.add_column(style="bold", no_wrap=True)
    table.add_column()
    for check in checks:
        mark, style = _MARKS[check.status]
        detail = Text(check.detail, style="dim" if check.status is Status.SKIPPED else "")
        if check.hint:
            detail.append("\n")
            detail.append_text(Text.assemble(("Hint: ", "bold"), check.hint))
        table.add_row(Text(mark, style=style), TITLES[check.name], detail)
    return Group(table, Text(""), _summary(checks))


def _summary(checks: list[Check]) -> Text:
    failed = [check for check in checks if check.status is Status.FAILED]
    warned = sum(1 for check in checks if check.status is Status.WARNING)
    if failed:
        return Text.assemble(
            ("✗ ", "red"), f"{TITLES[failed[0].name]} failed: fix it, then run octoxlabs doctor again."
        )
    if warned:
        return Text.assemble(("! ", "yellow"), f"The CLI works, with {warned} warning{'' if warned == 1 else 's'}.")
    return Text.assemble(("✓ ", "green"), "Everything works.")
