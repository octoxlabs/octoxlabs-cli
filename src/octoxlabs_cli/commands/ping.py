"""``octoxlabs ping``: check the connection and the API token."""

from __future__ import annotations

import time

import typer

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError
from octoxlabs_cli.output import Output
from octoxlabs_cli.state import get_state

EPILOG = """[bold]Examples[/bold]

  octoxlabs ping
  octoxlabs ping -o json
"""


def ping(ctx: typer.Context, output: OutputOption = None) -> None:
    """Check that the instance can be reached and accepts the API token."""
    state = get_state(ctx)
    out = Output.choose(output)
    client = state.client

    started = time.perf_counter()
    if not client.ping():
        raise CLIError(f"{client.base_url} answered the ping with an unexpected response")
    elapsed_ms = round((time.perf_counter() - started) * 1000)

    out.object(
        {"ok": True, "url": client.base_url, "elapsed_ms": elapsed_ms},
        summary=f"Connected to {client.base_url} in {elapsed_ms} ms",
    )
