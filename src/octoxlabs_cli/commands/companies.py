"""``octoxlabs companies``: the companies of a multi-tenant installation, and the domains they are served on.

Companies are kept by the main host, the address users sign in to before they switch company; a company's own
address does not serve these endpoints. Partners who run several customers on one installation use these commands to
see each customer's company and its domains.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

import typer
from octoxlabs import NotFoundError
from octoxlabs.models import Company, Domain

from octoxlabs_cli.commands._options import OutputOption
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
app.add_typer(domains_app)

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

Shows the company with every domain it is served on. {MAIN_HOST}
""",
)
def get_company(
    ctx: typer.Context,
    company: Annotated[str, typer.Argument(metavar="COMPANY", help="The company's id or exact name.")],
    output: OutputOption = None,
) -> None:
    """Show a company and its domains."""
    out = Output.choose(output)
    client = get_state(ctx).client
    with main_host():
        found = _company(client.companies, company)
        domains = [domain_record(domain) for domain in client.domains.iter(company_id=found.id)]
    if out.format is OutputFormat.TABLE:
        out.object(record(found) | {"domains": ", ".join(_domain_name(domain) for domain in domains) or None})
        return
    out.object(record(found) | {"domains": domains})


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
