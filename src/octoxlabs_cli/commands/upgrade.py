"""``octoxlabs upgrade``: upgrade the CLI the way it was installed."""

from __future__ import annotations

import shlex
import subprocess
import sys
import time
from typing import Annotated, Final

import typer

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.output import Output
from octoxlabs_cli.state import get_state
from octoxlabs_cli.updates import (
    PACKAGE,
    CheckCache,
    UpdateCheckError,
    current_version,
    detect_installation,
    installed_version,
    latest_version,
)

CHECK_TIMEOUT: Final = 10.0

EPILOG = """[bold]Examples[/bold]

  octoxlabs upgrade
  octoxlabs upgrade --check -o json
  octoxlabs upgrade --yes
"""


def upgrade(
    ctx: typer.Context,
    check: Annotated[bool, typer.Option("--check", help="Only look for a new version; change nothing.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Upgrade without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Upgrade the CLI to its latest version, the way it was installed."""
    out = Output.choose(output)
    current = current_version()
    prerelease = current.is_prerelease
    installation = detect_installation(prerelease=prerelease)
    try:
        latest = latest_version(prerelease=prerelease, timeout=CHECK_TIMEOUT)
    except UpdateCheckError as error:
        raise CLIError(
            f"Could not look for a new version on PyPI: {error}",
            exit_code=ExitCode.CONNECTION,
            hint="Check that this machine can reach pypi.org.",
        ) from error
    CheckCache.default(get_state(ctx).environ).set(latest, prerelease=prerelease, now=time.time())

    command = shlex.join(installation.command)
    result = {
        "current": str(current),
        "latest": str(latest),
        "update_available": latest > current,
        "install_method": installation.method.value,
        "command": command,
    }
    if not latest > current:
        out.object(result, summary=f"{PACKAGE} {current} is the latest version")
        return
    if check:
        out.object(result, summary=f"{PACKAGE} {latest} is available; you have {current}. Upgrade it with: {command}")
        return
    if not installation.automatic:
        raise CLIError(
            f"{PACKAGE} {latest} is available, but this installation ({installation.method}) is not upgraded "
            "automatically",
            hint=f"Upgrade it with: {command}",
        )
    if not yes:
        if not _can_prompt():
            raise CLIError("Upgrading needs a confirmation", exit_code=ExitCode.USAGE, hint="Pass --yes to upgrade.")
        typer.confirm(f"Upgrade {PACKAGE} from {current} to {latest} by running '{command}'?", abort=True, err=True)

    out.message(f"Running: {command}")
    try:
        # The child's output is progress, not the command's result: it goes to standard error.
        completed = subprocess.run(installation.command, stdout=sys.stderr, check=False)  # noqa: S603 - fixed argv
    except OSError as error:
        raise CLIError(f"Could not run '{command}': {error}", hint=f"Upgrade it with: {command}") from error
    if completed.returncode != 0:
        raise CLIError(f"'{command}' failed with exit code {completed.returncode}")
    installed = installed_version()
    if installed is not None and not installed > current:
        # The tool can succeed without upgrading, as pip does while PyPI's index lags behind a new release.
        raise CLIError(
            f"'{command}' finished, but {PACKAGE} is still {installed}",
            hint="PyPI can take a few minutes to serve a new version to installers. Try again later.",
        )
    upgraded_to = installed or latest
    out.object(
        {**result, "upgraded": True, "installed": str(installed) if installed else None},
        summary=f"Upgraded {PACKAGE} from {current} to {upgraded_to}",
    )


def _can_prompt() -> bool:
    return sys.stdin.isatty()
