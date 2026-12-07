"""Options shared by commands."""

from typing import Annotated

import typer

from octoxlabs_cli.env import ENV_OUTPUT
from octoxlabs_cli.output import OutputFormat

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
