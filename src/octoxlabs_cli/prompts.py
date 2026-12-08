"""Asking before a change: people confirm at a terminal, programs pass ``--yes``."""

from __future__ import annotations

import sys

import typer

from octoxlabs_cli.errors import CLIError, ExitCode


def can_prompt() -> bool:
    """Whether someone at a terminal can answer a question."""
    return sys.stdin.isatty()


def confirm(question: str, *, yes: bool, action: str, hint: str = "Pass --yes to go on.") -> None:
    """Go on when ``yes`` is set or the user agrees; else end the command.

    Without a terminal nobody can answer, so the change needs ``--yes``: a script or an agent makes it only when it
    asks for it outright. A declined question ends the command with exit code 1.
    """
    if yes:
        return
    if not can_prompt():
        raise CLIError(f"{action} needs a confirmation", exit_code=ExitCode.USAGE, hint=hint)
    typer.confirm(question, abort=True, err=True)


def read_secret(label: str, *, option: str) -> str:
    """A secret given with ``option``: asked for without echo at a terminal, else read from standard input.

    Secrets are never command-line arguments, which shell history and process listings keep.
    """
    if can_prompt():
        secret: str = typer.prompt(label, hide_input=True, confirmation_prompt=True, err=True)
    else:
        secret = sys.stdin.read().removesuffix("\n").removesuffix("\r")
    if not secret:
        raise typer.BadParameter(f"the {label.lower()} is empty", param_hint=option)
    return secret
