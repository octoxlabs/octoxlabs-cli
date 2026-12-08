"""``octoxlabs settings``: managing the platform, as under Settings in the web interface."""

from __future__ import annotations

import typer

from octoxlabs_cli.commands.settings import groups, users

app = typer.Typer(
    name="settings",
    help="Manage the platform: users, groups and permissions.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(users.app)
app.add_typer(groups.app)
app.add_typer(groups.permissions_app)
