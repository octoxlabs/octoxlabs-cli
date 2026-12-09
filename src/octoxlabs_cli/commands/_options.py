"""Options shared by commands."""

from typing import Annotated

import typer

from octoxlabs_cli.env import ENV_OUTPUT
from octoxlabs_cli.output import OutputFormat
from octoxlabs_cli.settings import parse_seconds

OutputOption = Annotated[
    OutputFormat | None,
    typer.Option(
        "--output",
        "-o",
        envvar=ENV_OUTPUT,
        case_sensitive=False,
        show_default=False,
        help="Output format: table, json or jsonl. Defaults to table at a terminal and JSON otherwise.",
    ),
]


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
        help="Stop waiting after this many seconds, with exit code 12; the work goes on on the server. "
        "No limit by default.",
    ),
]
