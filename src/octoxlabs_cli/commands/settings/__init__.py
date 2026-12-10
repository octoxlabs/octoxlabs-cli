"""``octoxlabs settings``: managing the platform, as under Settings in the web interface."""

from __future__ import annotations

import typer

from octoxlabs_cli.commands import owners
from octoxlabs_cli.commands.settings import configurations, groups, schedules, system, users

app = typer.Typer(
    name="settings",
    help="Manage the platform: users and groups, discovery schedules, the license, asset owners, and the advanced, "
    "LDAP, SMTP, syslog and AVM configurations.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
for group in (
    users.app,
    groups.app,
    groups.permissions_app,
    schedules.app,
    system.system_app,
    system.license_app,
    configurations.advanced_app,
    configurations.ldap_app,
    configurations.smtp_app,
    configurations.syslog_app,
    configurations.avm_app,
    owners.settings_app,
):
    app.add_typer(group)
