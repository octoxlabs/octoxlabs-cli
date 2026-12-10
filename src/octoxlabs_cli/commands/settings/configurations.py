"""``octoxlabs settings advanced``, ``ldap``, ``smtp``, ``syslog`` and ``avm``: the platform's single-record
configurations."""

from __future__ import annotations

import json
from enum import StrEnum
from typing import Annotated, Any

import typer
from octoxlabs import UNSET
from octoxlabs.models import AvmConfiguration, LdapConfiguration, SmtpConfiguration, SyslogConfiguration

from octoxlabs_cli import prompts
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError
from octoxlabs_cli.output import Output
from octoxlabs_cli.state import get_state

advanced_app = typer.Typer(
    name="advanced",
    help="Retention, merge recommendations, sign-in rules and other platform-wide switches.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
ldap_app = typer.Typer(
    name="ldap",
    help="Sign-in with directory passwords. Read-only here: change it in the web interface.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
smtp_app = typer.Typer(
    name="smtp",
    help="The mail server the platform sends notifications and reports through.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
syslog_app = typer.Typer(
    name="syslog",
    help="The syslog server the platform sends its activity to.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

avm_app = typer.Typer(
    name="avm",
    help="Octox Labs' vulnerability management service (AVM), which enriches the vulnerability inventory.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

TRUE_WORDS = frozenset({"true", "yes", "on", "1"})
FALSE_WORDS = frozenset({"false", "no", "off", "0"})


class SyslogProtocol(StrEnum):
    UDP = "udp"
    TCP = "tcp"


# -- Advanced -------------------------------------------------------------------------------------------------------


@advanced_app.command(
    "get",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs settings advanced get\n  octoxlabs settings advanced get -o json\n",
)
def get_advanced(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the advanced configuration."""
    Output.choose(output).object(get_state(ctx).client.advanced_configuration.get())


@advanced_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings advanced update log_keep_days=30
  octoxlabs settings advanced update mandatory_otp=true discovery_keep_days=90

The fields are those advanced get shows; a value is read as the type of the field's current value, so true and false
for switches and whole numbers for days.
""",
)
def update_advanced(
    ctx: typer.Context,
    settings: Annotated[list[str], typer.Argument(metavar="FIELD=VALUE", help="A field to change, and its value.")],
    output: OutputOption = None,
) -> None:
    """Change fields of the advanced configuration."""
    out = Output.choose(output)
    advanced = get_state(ctx).client.advanced_configuration
    current = advanced.get()
    changes: dict[str, Any] = {}
    for setting in settings:
        name, equals, text = setting.partition("=")
        name = name.strip()
        if not equals or not name:
            raise typer.BadParameter(f"{setting} is not FIELD=VALUE", param_hint="FIELD=VALUE")
        if name not in current:
            raise typer.BadParameter(
                f"{name} is not a field of the advanced configuration; the fields are {', '.join(sorted(current))}",
                param_hint="FIELD=VALUE",
            )
        changes[name] = _typed(name, text.strip(), current[name])
    updated = advanced.update(changes)
    out.object(updated, summary=f"Updated {', '.join(f'{name}={json.dumps(changes[name])}' for name in changes)}")


def _typed(name: str, text: str, current: Any) -> Any:
    """``text`` as the type of the field's current value."""
    if isinstance(current, bool):
        if text.lower() in TRUE_WORDS:
            return True
        if text.lower() in FALSE_WORDS:
            return False
        raise typer.BadParameter(f"{name} is true or false, not {text}", param_hint="FIELD=VALUE")
    if isinstance(current, int):
        try:
            return int(text)
        except ValueError:
            raise typer.BadParameter(f"{name} is a whole number, not {text}", param_hint="FIELD=VALUE") from None
    if current is None and text.lower() in ("null", "none", ""):
        return None
    return text


# -- LDAP -----------------------------------------------------------------------------------------------------------


def ldap_record(ldap: LdapConfiguration) -> dict[str, Any]:
    return {
        "host": ldap.host,
        "port": ldap.port,
        "domain": ldap.domain,
        "authentication_type": ldap.authentication_type,
        "use_ssl": ldap.use_ssl,
        "has_certificate": ldap.has_certificate,
        "use_upn": ldap.use_upn,
        "group_check_enabled": ldap.group_check_enabled,
        "auto_register": ldap.auto_register,
    }


@ldap_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings ldap get\n")
def get_ldap(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the LDAP configuration."""
    out = Output.choose(output)
    ldap = get_state(ctx).client.ldap_configuration.get()
    if ldap is None or not (ldap.domain or ldap.host):
        out.message("LDAP sign-in is not configured.")
    out.object(ldap_record(ldap) if ldap is not None else {})


# -- SMTP -----------------------------------------------------------------------------------------------------------


def smtp_record(smtp: SmtpConfiguration) -> dict[str, Any]:
    return {
        "host": smtp.host,
        "port": smtp.port,
        "sender": smtp.sender,
        "username": smtp.username,
        "has_password": smtp.has_password,
        "use_tls": smtp.use_tls,
        "last_check_ok": smtp.last_check_ok,
    }


@smtp_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings smtp get\n")
def get_smtp(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the SMTP configuration. The password is never shown; has_password says whether there is one."""
    Output.choose(output).object(smtp_record(get_state(ctx).client.smtp.get()))


@smtp_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings smtp update --host mail.example.com --port 587 --tls --sender octox@example.com
  printf '%s' "$SMTP_PASSWORD" | octoxlabs settings smtp update --username octox --password-stdin

The stored password is kept unless --password-stdin is given, even when the host changes: give it again when
pointing the platform at another mail server.
""",
)
def update_smtp(
    ctx: typer.Context,
    host: Annotated[str | None, typer.Option(show_default=False, help="The mail server.")] = None,
    port: Annotated[int | None, typer.Option(min=1, max=65535, show_default=False, help="Its port.")] = None,
    sender: Annotated[str | None, typer.Option(show_default=False, help="The address mails come from.")] = None,
    username: Annotated[str | None, typer.Option(show_default=False, help="The user to sign in as.")] = None,
    password_stdin: Annotated[
        bool,
        typer.Option(
            "--password-stdin",
            help="Read the password from standard input; at a terminal, ask for it without showing it.",
        ),
    ] = False,
    tls: Annotated[bool | None, typer.Option("--tls/--no-tls", show_default=False, help="Use STARTTLS.")] = None,
    output: OutputOption = None,
) -> None:
    """Change the SMTP configuration. Only the options given change."""
    out = Output.choose(output)
    if host is None and port is None and sender is None and username is None and not password_stdin and tls is None:
        raise typer.BadParameter(
            "give at least one of --host, --port, --sender, --username, --password-stdin, --tls or --no-tls"
        )
    password = prompts.read_secret("Password", option="--password-stdin") if password_stdin else None
    smtp = get_state(ctx).client.smtp
    if password is None and (host is not None or port is not None):
        current = smtp.get()
        if current.has_password and (host or current.host, port or current.port) != (current.host, current.port):
            out.warning(
                f"The stored password stays, and the platform signs in to {host or current.host} with it. If that "
                "is another server, give the password again with --password-stdin."
            )
    updated = smtp.update(host=host, port=port, sender=sender, username=username, password=password, use_tls=tls)
    out.object(smtp_record(updated), summary="Updated the SMTP configuration")


@smtp_app.command(
    "test",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings smtp test --to soc@example.com
  octoxlabs settings smtp test --to soc@example.com --to admin@example.com

Sends with the stored configuration; change it first with: octoxlabs settings smtp update
""",
)
def send_test_mail(
    ctx: typer.Context,
    to: Annotated[list[str], typer.Option("--to", metavar="EMAIL", help="An address to send the test mail to.")],
    output: OutputOption = None,
) -> None:
    """Send a test mail."""
    out = Output.choose(output)
    recipients = list(dict.fromkeys(to))
    smtp = get_state(ctx).client.smtp
    if not smtp.get().host:
        raise CLIError(
            "No mail server is set", hint="Set one with: octoxlabs settings smtp update --host HOST --sender ADDRESS"
        )
    smtp.test(recipients)
    out.object({"sent": True, "to": recipients}, summary=f"Sent a test mail to {', '.join(recipients)}")


# -- Syslog ---------------------------------------------------------------------------------------------------------


def syslog_record(syslog: SyslogConfiguration) -> dict[str, Any]:
    return {
        "host": syslog.host,
        "port": syslog.port,
        "protocol": syslog.protocol,
        "send_user_activities": syslog.send_user_activities,
        "send_discovery_logs": syslog.send_discovery_logs,
    }


@syslog_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings syslog get\n")
def get_syslog(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the syslog configuration. An empty host means syslog is off."""
    Output.choose(output).object(syslog_record(get_state(ctx).client.syslog.get()))


@syslog_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings syslog update --host logs.example.com --protocol tcp --port 6514
  octoxlabs settings syslog update --no-user-activities
  octoxlabs settings syslog update --host ''      # turn syslog off
""",
)
def update_syslog(
    ctx: typer.Context,
    host: Annotated[
        str | None, typer.Option(show_default=False, help="The syslog server; '' turns syslog off.")
    ] = None,
    port: Annotated[int | None, typer.Option(min=1, max=65535, show_default=False, help="Its port.")] = None,
    protocol: Annotated[
        SyslogProtocol | None, typer.Option(case_sensitive=False, show_default=False, help="udp or tcp.")
    ] = None,
    user_activities: Annotated[
        bool | None,
        typer.Option("--user-activities/--no-user-activities", show_default=False, help="Send what users do."),
    ] = None,
    discovery_logs: Annotated[
        bool | None,
        typer.Option("--discovery-logs/--no-discovery-logs", show_default=False, help="Send discovery logs."),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change the syslog configuration. Only the options given change."""
    out = Output.choose(output)
    if host is None and port is None and protocol is None and user_activities is None and discovery_logs is None:
        raise typer.BadParameter(
            "give at least one of --host, --port, --protocol, --[no-]user-activities or --[no-]discovery-logs"
        )
    updated = get_state(ctx).client.syslog.update(
        host=host,
        port=port,
        protocol=protocol.value if protocol is not None else None,
        send_user_activities=user_activities,
        send_discovery_logs=discovery_logs,
    )
    out.object(syslog_record(updated), summary="Updated the syslog configuration")


@syslog_app.command("test", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings syslog test\n")
def send_test_message(ctx: typer.Context, output: OutputOption = None) -> None:
    """Send a test message to the syslog server."""
    out = Output.choose(output)
    syslog = get_state(ctx).client.syslog
    if not syslog.get().host:
        raise CLIError(
            "Syslog is off: no server is set", hint="Set one with: octoxlabs settings syslog update --host HOST"
        )
    answer = syslog.test()
    out.object({"sent": True, "detail": answer}, summary=answer or "Sent a test message")


# -- AVM ------------------------------------------------------------------------------------------------------------


def avm_record(avm: AvmConfiguration) -> dict[str, Any]:
    return {
        "enabled": avm.enabled,
        "has_token": avm.has_token,
        "http_proxy": avm.http_proxy or None,
        "https_proxy": avm.https_proxy or None,
        "proxy_username": avm.proxy_username or None,
        "has_proxy_password": avm.has_proxy_password,
        "enrichment_query_id": avm.enrichment_query_id,
        "last_check_ok": avm.last_check_ok,
    }


@avm_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings avm get\n")
def get_avm(ctx: typer.Context, output: OutputOption = None) -> None:
    """Show the AVM configuration. The token and the proxy password are never shown."""
    Output.choose(output).object(avm_record(get_state(ctx).client.avm.get()))


@avm_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings avm update --disable
  printf '%s' "$AVM_TOKEN" | octoxlabs settings avm update --token-stdin
  octoxlabs settings avm update --https-proxy http://proxy:3128 --proxy-username octox --proxy-password-stdin
  octoxlabs settings avm update --enrichment-query 5f0c2a1e-vulns     # only the records this query matches
  octoxlabs settings avm update --enrichment-query none               # every record

The stored proxy password is kept unless --proxy-password-stdin is given, even when a proxy changes: give it again
when pointing the platform at another proxy. '' clears a proxy setting.
""",
)
def update_avm(
    ctx: typer.Context,
    enable: Annotated[
        bool | None, typer.Option("--enable/--disable", show_default=False, help="Turn enrichment on or off.")
    ] = None,
    token_stdin: Annotated[
        bool,
        typer.Option(
            "--token-stdin",
            help="Read the AVM token from standard input; at a terminal, ask for it without showing it.",
        ),
    ] = False,
    http_proxy: Annotated[str | None, typer.Option(metavar="URL", show_default=False, help="The HTTP proxy.")] = None,
    https_proxy: Annotated[
        str | None, typer.Option(metavar="URL", show_default=False, help="The HTTPS proxy.")
    ] = None,
    proxy_username: Annotated[
        str | None, typer.Option(metavar="USER", show_default=False, help="The user to sign in to the proxy as.")
    ] = None,
    proxy_password_stdin: Annotated[
        bool,
        typer.Option(
            "--proxy-password-stdin",
            help="Read the proxy password from standard input; at a terminal, ask for it without showing it.",
        ),
    ] = False,
    enrichment_query: Annotated[
        str | None,
        typer.Option(
            metavar="QUERY_ID",
            show_default=False,
            help="A saved vulnerability query: only its records are enriched; none enriches every record.",
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change the AVM configuration. Only the options given change."""
    out = Output.choose(output)
    given = (enable, http_proxy, https_proxy, proxy_username, enrichment_query)
    if all(value is None for value in given) and not token_stdin and not proxy_password_stdin:
        raise typer.BadParameter(
            "give at least one of --enable, --disable, --token-stdin, --http-proxy, --https-proxy, --proxy-username, "
            "--proxy-password-stdin and --enrichment-query"
        )
    if token_stdin and proxy_password_stdin and not prompts.can_prompt():
        raise typer.BadParameter(
            "standard input holds one secret: give --token-stdin and --proxy-password-stdin in two runs",
            param_hint="--proxy-password-stdin",
        )
    token = prompts.read_secret("AVM token", option="--token-stdin") if token_stdin else None
    password = prompts.read_secret("Proxy password", option="--proxy-password-stdin") if proxy_password_stdin else None
    avm = get_state(ctx).client.avm
    if password is None and (http_proxy or https_proxy):
        current = avm.get()
        moved = [
            proxy
            for proxy, now in ((http_proxy, current.http_proxy), (https_proxy, current.https_proxy))
            if proxy and proxy != now
        ]
        if current.has_proxy_password and moved:
            out.warning(
                f"The stored proxy password stays, and the platform signs in to {moved[0]} with it. If that is "
                "another proxy, give the password again with --proxy-password-stdin."
            )
    query: Any = (
        UNSET if enrichment_query is None else None if enrichment_query.casefold() == "none" else enrichment_query
    )
    updated = avm.update(
        enabled=enable,
        token=token,
        http_proxy=http_proxy,
        https_proxy=https_proxy,
        proxy_username=proxy_username,
        proxy_password=password,
        enrichment_query_id=query,
    )
    out.object(avm_record(updated), summary="Updated the AVM configuration")


@avm_app.command(
    "test",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs settings avm test\n\n"
    "Tests the stored configuration; change it first with: octoxlabs settings avm update\n",
)
def check_avm(ctx: typer.Context, output: OutputOption = None) -> None:
    """Reach the AVM service with the stored token and proxies. Exit code 8 when it cannot be reached."""
    out = Output.choose(output)
    avm = get_state(ctx).client.avm
    if not avm.get().has_token:
        raise CLIError("No AVM token is set", hint="Set one with: octoxlabs settings avm update --token-stdin")
    message = avm.test() or "Reached the AVM service"
    out.object({"ok": True, "detail": message}, summary=message)
