"""``octoxlabs companies``: the companies of a multi-tenant installation, and the domains they are served on.

Companies are kept by the main host, the address users sign in to before they switch company; a company's own
address does not serve these endpoints. Partners who run several customers on one installation use these commands to
see each customer's company, its domains and its admins, and to add, rename, move and remove domains.

Making a domain primary, and renaming or moving a primary domain, is left to the web interface: switching to a
company sends the browser to its primary domain with a sign-in token, so an API token may not choose where that is.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

import typer
from octoxlabs import NotFoundError, OctoxLabs
from octoxlabs.models import Company, CompanyAdmin, Domain

from octoxlabs_cli import prompts
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.env import ENV_URL
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.state import get_state

MAIN_HOST = (
    "Run it against the main host, the address you sign in to before you switch company: company addresses do not "
    "serve it."
)

app = typer.Typer(
    name="companies",
    help=f"Companies of a multi-tenant installation, and their domains. {MAIN_HOST}",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
domains_app = typer.Typer(
    name="domains",
    help=f"The domain names companies are served on. {MAIN_HOST}",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
admins_app = typer.Typer(
    name="admins",
    help="The main host's users who administer each company. They are added and removed in the web interface. "
    + MAIN_HOST,
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(domains_app)
app.add_typer(admins_app)

PRIMARY = "A domain is made primary, and a primary domain is renamed or moved, in the web interface only."

COLUMNS = (
    Column("id", "ID"),
    Column("name", "Name"),
    Column("domain", "Primary domain"),
    Column("active", "Active"),
    Column("main", "Main"),
)
DOMAIN_COLUMNS = (
    Column("id", "ID"),
    Column("domain", "Domain"),
    Column("company_id", "Company ID"),
    Column("company", "Company"),
    Column("primary", "Primary"),
)
ADMIN_COLUMNS = (
    Column("id", "ID"),
    Column("username", "User"),
    Column("user_id", "User ID"),
    Column("company", "Company"),
    Column("company_id", "Company ID"),
)


def record(company: Company) -> dict[str, Any]:
    return {
        "id": company.id,
        "name": company.name,
        "domain": company.domain,
        "active": company.is_active,
        "main": company.is_constant,
    }


def domain_record(domain: Domain) -> dict[str, Any]:
    return {
        "id": domain.id,
        "domain": domain.domain,
        "company_id": domain.company_id,
        "company": domain.company_name,
        "primary": domain.is_primary,
    }


def admin_record(admin: CompanyAdmin) -> dict[str, Any]:
    return {
        "id": admin.id,
        "username": admin.username,
        "user_id": admin.user_id,
        "company": admin.company_name,
        "company_id": admin.company_id,
    }


@contextmanager
def main_host() -> Iterator[None]:
    """Explain the 404 a company's address answers for these endpoints: the route is not there, unlike a record."""
    try:
        yield
    except NotFoundError as error:
        if isinstance(error.body, dict):
            raise
        raise CLIError(
            "Company commands work only on the main host (the one you sign in to before switching company); this "
            "URL serves a company.",
            exit_code=ExitCode.NOT_FOUND,
            hint=f"Set {ENV_URL} to the main host's address.",
        ) from None


@app.command(
    "list",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs companies list
  octoxlabs companies list --search acme -o json

{MAIN_HOST}
""",
)
def list_companies(
    ctx: typer.Context,
    search: Annotated[
        str | None, typer.Option("--search", "-s", show_default=False, help="Only companies whose name has this.")
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the companies."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    companies = get_state(ctx).client.companies
    listing = Listing(lambda page, size: companies.list(search=search, page=page, size=size), window)
    with main_host():
        shown = out.rows((record(company) for company in listing), COLUMNS)
    mention_more(out, listing.total, shown, "companies", window)


@app.command(
    "get",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs companies get 4
  octoxlabs companies get acme -o json

Shows the company with every domain it is served on and its admins. {MAIN_HOST}
""",
)
def get_company(
    ctx: typer.Context,
    company: Annotated[str, typer.Argument(metavar="COMPANY", help="The company's id or exact name.")],
    output: OutputOption = None,
) -> None:
    """Show a company, its domains and its admins."""
    out = Output.choose(output)
    client = get_state(ctx).client
    with main_host():
        found = _company(client.companies, company)
        domains = [domain_record(domain) for domain in client.domains.iter(company_id=found.id)]
        admins = [
            {"id": admin.id, "username": admin.username, "user_id": admin.user_id}
            for admin in client.company_admins.iter(company_id=found.id)
        ]
    if out.format is OutputFormat.TABLE:
        out.object(
            record(found)
            | {
                "domains": ", ".join(_domain_name(domain) for domain in domains) or None,
                "admins": ", ".join(str(admin["username"]) for admin in admins) or None,
            }
        )
        return
    out.object(record(found) | {"domains": domains, "admins": admins})


def _domain_name(domain: dict[str, Any]) -> str:
    return f"{domain['domain']} (primary)" if domain["primary"] else str(domain["domain"])


def _company(companies: Any, value: str) -> Company:
    if value.isdigit():
        company: Company = companies.get(int(value))
        return company
    named: Company | None = companies.find(value)
    if named is None:
        raise CLIError(
            f"No company is named {value!r}",
            exit_code=ExitCode.NOT_FOUND,
            hint="List the companies with: octoxlabs companies list",
        )
    return named


@domains_app.command(
    "list",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs companies domains list
  octoxlabs companies domains list --company 4
  octoxlabs companies domains list --search example.com -o json

{MAIN_HOST}
""",
)
def list_domains(
    ctx: typer.Context,
    company: Annotated[
        str | None,
        typer.Option(
            "--company", "-c", metavar="COMPANY", show_default=False, help="Only this company's, by id or name."
        ),
    ] = None,
    search: Annotated[
        str | None, typer.Option("--search", "-s", show_default=False, help="Only domains that have this.")
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the domains companies are served on, the newest first."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client
    with main_host():
        company_id = None if company is None else _company(client.companies, company).id
        listing = Listing(
            lambda page, size: client.domains.list(company_id=company_id, search=search, page=page, size=size), window
        )
        shown = out.rows((domain_record(domain) for domain in listing), DOMAIN_COLUMNS)
    mention_more(out, listing.total, shown, "domains", window)


DomainArgument = Annotated[str, typer.Argument(metavar="DOMAIN", help="The domain's id or exact name.")]
YesOption = Annotated[bool, typer.Option("--yes", "-y", help="Remove without asking first.")]


def _domain(client: OctoxLabs, value: str) -> Domain:
    if value.isdigit():
        return client.domains.get(int(value))
    found = client.domains.find(value)
    if found is None:
        raise CLIError(
            f"No domain is named {value!r}",
            exit_code=ExitCode.NOT_FOUND,
            hint=f"List the domains with: octoxlabs companies domains list --search {value}",
        )
    return found


@domains_app.command(
    "add",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs companies domains add acme.example.com --company acme
  octoxlabs companies domains add 10.0.0.20 -c 4 -o json

The new domain is not primary. {PRIMARY} {MAIN_HOST}
""",
)
def add_domain(
    ctx: typer.Context,
    domain: Annotated[str, typer.Argument(metavar="NAME", help="The domain name or address to serve the company on.")],
    company: Annotated[
        str, typer.Option("--company", "-c", metavar="COMPANY", help="The company, by id or exact name.")
    ],
    output: OutputOption = None,
) -> None:
    """Serve a company on another domain name."""
    out = Output.choose(output)
    client = get_state(ctx).client
    with main_host():
        created = client.domains.create(_company(client.companies, company).id, domain.strip())
    out.object(
        domain_record(created), summary=f"Added {created.domain} to {created.company_name or created.company_id}"
    )


@domains_app.command(
    "update",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs companies domains update old.example.com --rename new.example.com
  octoxlabs companies domains update 12 --company globex

{PRIMARY} The main host's own domains, and the one this command connects to, cannot be renamed or moved either.
{MAIN_HOST}
""",
)
def update_domain(
    ctx: typer.Context,
    domain: DomainArgument,
    rename: Annotated[
        str | None, typer.Option("--rename", metavar="NAME", show_default=False, help="A new domain name.")
    ] = None,
    company: Annotated[
        str | None,
        typer.Option(
            "--company", "-c", metavar="COMPANY", show_default=False, help="Move it to this company, by id or name."
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Rename a domain, or move it to another company."""
    out = Output.choose(output)
    if rename is None and company is None:
        raise typer.BadParameter("give --rename or --company", param_hint="--rename")
    client = get_state(ctx).client
    with main_host():
        found = _domain(client, domain)
        if found.is_primary:
            raise CLIError(
                f"{found.domain} is the primary domain of {found.company_name or found.company_id}",
                exit_code=ExitCode.PERMISSION_DENIED,
                hint="Rename or move it in the web interface, or add another with: octoxlabs companies domains add",
            )
        company_id = None if company is None else _company(client.companies, company).id
        updated = client.domains.update(
            found.id, domain=rename.strip() if rename is not None else None, company_id=company_id
        )
    out.object(domain_record(updated), summary=f"Updated {updated.domain}")


@domains_app.command(
    "delete",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs companies domains delete old.example.com
  octoxlabs companies domains delete 12 --yes

A primary domain, the main host's own domains and the one this command connects to cannot be removed. {MAIN_HOST}
""",
)
def delete_domain(
    ctx: typer.Context,
    domain: DomainArgument,
    yes: YesOption = False,
    output: OutputOption = None,
) -> None:
    """Stop serving a company on a domain name."""
    out = Output.choose(output)
    client = get_state(ctx).client
    with main_host():
        found = _domain(client, domain)
        if found.is_primary:
            raise CLIError(
                f"{found.domain} is the primary domain of {found.company_name or found.company_id}",
                exit_code=ExitCode.PERMISSION_DENIED,
                hint="Make another domain primary in the web interface first.",
            )
        prompts.confirm(
            f"Remove {found.domain} from {found.company_name or found.company_id}? The company stops answering on it.",
            yes=yes,
            action="Removing a domain",
        )
        client.domains.delete(found.id)
    out.object({"deleted": [found.id]}, summary=f"Removed {found.domain}")


@admins_app.command(
    "list",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs companies admins list
  octoxlabs companies admins list --company acme
  octoxlabs companies admins list --user ayse -o json

{MAIN_HOST}
""",
)
def list_admins(
    ctx: typer.Context,
    company: Annotated[
        str | None,
        typer.Option(
            "--company", "-c", metavar="COMPANY", show_default=False, help="Only this company's, by id or name."
        ),
    ] = None,
    user: Annotated[
        str | None,
        typer.Option(
            "--user",
            "-u",
            metavar="USER",
            show_default=False,
            help="Only the companies this main host user administers, by id or username.",
        ),
    ] = None,
    search: Annotated[
        str | None,
        typer.Option("--search", "-s", show_default=False, help="Only admins whose username or company has this."),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List who administers each company."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client
    with main_host():
        company_id = None if company is None else _company(client.companies, company).id
        user_id = None if user is None else lookup.user(client, user).id
        listing = Listing(
            lambda page, size: client.company_admins.list(
                company_id=company_id, user_id=user_id, search=search, page=page, size=size
            ),
            window,
        )
        shown = out.rows((admin_record(admin) for admin in listing), ADMIN_COLUMNS)
    mention_more(out, listing.total, shown, "admins", window)
