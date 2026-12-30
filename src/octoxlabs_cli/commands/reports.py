"""``octoxlabs reports``: make reports from queries or dashboards, wait for them and download them."""

from __future__ import annotations

import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs, WaitTimeoutError
from octoxlabs.models import Inventory, Report, ReportSchedule, ReportStatus

from octoxlabs_cli import inventories
from octoxlabs_cli.commands._options import IntervalOption, OutputOption, WaitTimeoutOption, split_commas, split_ids
from octoxlabs_cli.commands.settings.schedules import parse_at, parse_days
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="reports",
    help="Reports made from queries or dashboards: make them, wait for them and download them.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
schedules_app = typer.Typer(
    name="schedules",
    help="Schedules that make a report again and again: weekly, monthly, or every few weeks.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(schedules_app)

COLUMNS = (
    Column("id", "Id"),
    Column("title", "Title"),
    Column("status", "Status"),
    Column("template", "Template"),
    Column("format", "Format"),
    Column("inventory", "Inventory"),
    Column("created_at", "Created"),
    Column("created_by", "By"),
)
SCHEDULE_COLUMNS = (
    Column("id", "Id"),
    Column("name", "Name"),
    Column("enabled", "Enabled"),
    Column("when", "When"),
    Column("initial_report", "Report"),
    Column("queries", "Queries"),
)
DAY_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")


class Format(StrEnum):
    CSV = "csv"
    PDF = "pdf"
    XLSX = "xlsx"
    JSON = "json"

    @property
    def api_value(self) -> Any:
        return "excel" if self is Format.XLSX else self.value


class Template(StrEnum):
    QUERY_REPORT = "query_report"
    ADAPTER_BY_DEVICE = "adapter_by_device"
    VULNERABILITY_BY_DEVICE = "vulnerability_by_device"
    SOFTWARE_BY_DEVICE = "software_by_device"
    DEVICE_BY_SOFTWARE = "device_by_software"
    GROUP_BY = "group_by"
    VULNERABLE_SOFTWARE_BY_DEVICE = "vulnerable_software_by_device"
    HEALTH_CHECK = "health_check"
    CBOM = "cbom"


class Status(StrEnum):
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"
    PARTIAL = "partial"

    @property
    def report_status(self) -> ReportStatus:
        return ReportStatus.PARTIALLY_SUCCESS if self is Status.PARTIAL else ReportStatus[self.name]


ReportArgument = Annotated[int, typer.Argument(metavar="ID", help="The report's id.")]
FileOption = Annotated[
    Path | None,
    typer.Option(
        "--file",
        "-O",
        metavar="PATH",
        show_default=False,
        help="Where to save the file: a directory (the current one by default) or a file name; - writes it to "
        "standard output.",
    ),
]
ForceOption = Annotated[bool, typer.Option("--force", help="Replace a file that is there already.")]


def _status_name(status: ReportStatus) -> str:
    return "partial" if status is ReportStatus.PARTIALLY_SUCCESS else status.name.lower()


def _format_name(value: str) -> str:
    return "xlsx" if value == "excel" else value


def record(report: Report) -> dict[str, Any]:
    """A report as the commands show it; a report of one file shows the file's details as its own."""
    items = [
        {
            "title": item.title,
            "template": item.template,
            "format": _format_name(item.report_format),
            "inventory": inventories.name_of(item.inventory),
            "queries": item.query_names,
            "dashboards": item.dashboard_names,
            "fields": item.fields,
            "file_name": item.file_name,
            "status": _status_name(item.status),
        }
        for item in report.items
    ]
    single = items[0] if len(items) == 1 else {}
    return {
        "id": report.id,
        "title": report.title,
        "status": _status_name(report.status),
        "template": single.get("template"),
        "format": single.get("format"),
        "inventory": single.get("inventory"),
        "queries": single.get("queries"),
        "dashboards": single.get("dashboards"),
        "description": report.description or None,
        "discovery_id": report.discovery_id,
        "schedule": report.schedule_name,
        "is_public": report.is_public,
        "created_by": report.created_by,
        "created_at": report.created_at,
        "items": items,
    }


# -- What a report holds ----------------------------------------------------------------------------------------------

TitleOption = Annotated[str, typer.Option("--title", "-t", show_default=False, help="The report's title.")]
FormatOption = Annotated[
    Format, typer.Option("--format", case_sensitive=False, show_default=False, help="csv, pdf, xlsx or json.")
]
TemplateOption = Annotated[Template, typer.Option(case_sensitive=False, help="What the report holds; see below.")]
QueryIdOption = Annotated[
    list[str] | None,
    typer.Option(
        "--query-id",
        "-q",
        metavar="ID",
        show_default=False,
        help="A saved query. Repeat it, or separate ids with commas.",
    ),
]
QueryOption = Annotated[str | None, typer.Option(show_default=False, help="A query; '' matches every record.")]
DashboardOption = Annotated[
    list[str] | None,
    typer.Option(
        metavar="ID", show_default=False, help="A dashboard to put in a PDF. Repeat it, or separate ids with commas."
    ),
]
InventoryOption = Annotated[
    list[str] | None,
    typer.Option(
        "--inventory",
        "-i",
        metavar="INVENTORY",
        show_default=False,
        help="The inventory; devices by default. A cbom takes pqc, certificates or, repeated or separated with a "
        "comma, both; both by default.",
    ),
]
FieldOption = Annotated[
    list[str] | None,
    typer.Option(
        "--field", "-f", metavar="FIELD", show_default=False, help="A field of the records; comma-separated."
    ),
]
GroupByOption = Annotated[
    str | None, typer.Option(metavar="FIELD", show_default=False, help="The field group_by groups records by.")
]
DescriptionOption = Annotated[str | None, typer.Option(show_default=False, help="The report's description.")]
LogoOption = Annotated[bool, typer.Option("--logo", help="Put your logo on a PDF.")]
MailToOption = Annotated[
    list[str] | None,
    typer.Option(
        "--to",
        metavar="EMAIL",
        show_default=False,
        help="Mail the report to this address once it is made; repeat it or separate addresses with commas.",
    ),
]
MailCcOption = Annotated[
    list[str] | None,
    typer.Option("--cc", metavar="EMAIL", show_default=False, help="Copy the mail to this address; repeatable."),
]
MailSubjectOption = Annotated[
    str | None, typer.Option("--subject", show_default=False, help="The mail's subject; Your report is ready.")
]
MailBodyOption = Annotated[str | None, typer.Option("--body", show_default=False, help="The mail's text.")]


def _addresses(values: list[str] | None) -> list[str]:
    return [address.strip() for value in values or () for address in value.split(",") if address.strip()]


CBOM_INVENTORIES = (Inventory.CRYPTOGRAPHY, Inventory.CERTIFICATE)
"""The inventories a CBOM can hold, in the server's order: --query filters the first one chosen."""


def _inventories(template: Template, values: list[str] | None) -> tuple[Inventory, list[Inventory] | None]:
    """The report's inventory and, for a CBOM limited to some inventories, those."""
    chosen = list(dict.fromkeys(kind for value in split_commas(values) or () if (kind := inventories.parse(value))))
    if template is not Template.CBOM:
        if len(chosen) > 1:
            raise typer.BadParameter("only the cbom template takes several inventories", param_hint="--inventory")
        return (chosen[0] if chosen else Inventory.DEVICE), None
    others = [inventories.name_of(kind) or kind.value for kind in chosen if kind not in CBOM_INVENTORIES]
    if others:
        raise typer.BadParameter(
            f"a cbom report holds pqc and certificates, not {', '.join(others)}", param_hint="--inventory"
        )
    ordered = [kind for kind in CBOM_INVENTORIES if kind in chosen]
    return (ordered or CBOM_INVENTORIES)[0], ordered or None


def _content(
    *,
    report_format: Format,
    template: Template,
    query_id: list[str] | None,
    query: str | None,
    dashboard: list[str] | None,
    inventory: list[str] | None,
    field: list[str] | None,
    group_by: str | None,
    description: str | None,
    logo: bool,
    mail_to: list[str] | None,
    mail_cc: list[str] | None,
    mail_subject: str | None,
    mail_body: str | None,
) -> dict[str, Any]:
    """What a report holds and who it is mailed to, as the SDK takes them."""
    if template is Template.GROUP_BY and not group_by:
        raise typer.BadParameter("the group_by template needs --group-by FIELD", param_hint="--group-by")
    if mail_cc and not mail_to:
        raise typer.BadParameter("--cc needs --to", param_hint="--cc")
    fields = [name.strip() for value in field or () for name in value.split(",") if name.strip()]
    kind, cbom_inventories = _inventories(template, inventory)
    options: dict[str, Any] = {}
    if group_by:
        options["group_by_field"] = group_by
    if cbom_inventories:
        options["inventories"] = [item.report_name for item in cbom_inventories]
    return {
        "report_format": report_format.api_value,
        "template": template.value,
        "query_ids": split_commas(query_id),
        "query": query,
        "dashboard_ids": split_ids(dashboard, "--dashboard"),
        "inventory": kind,
        "fields": fields or None,
        "description": description,
        "options": options or None,
        "include_logo": logo or None,
        "mail_to": _addresses(mail_to) or None,
        "mail_cc": _addresses(mail_cc) or None,
        "mail_subject": mail_subject,
        "mail_body": mail_body,
    }


# -- Listing and reading --------------------------------------------------------------------------------------------


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs reports list
  octoxlabs reports list --status failed
  octoxlabs reports list --template group_by --format xlsx -i devices
  octoxlabs reports list --scheduled -s weekly --all -o jsonl
""",
)
def list_reports(
    ctx: typer.Context,
    status: Annotated[
        Status | None,
        typer.Option(case_sensitive=False, show_default=False, help="processing, done, failed or partial."),
    ] = None,
    template: Annotated[
        Template | None, typer.Option(case_sensitive=False, show_default=False, help="Only reports of this template.")
    ] = None,
    report_format: Annotated[
        Format | None,
        typer.Option("--format", case_sensitive=False, show_default=False, help="Only reports with a file of it."),
    ] = None,
    inventory: Annotated[
        str | None,
        typer.Option(
            "--inventory", "-i", metavar="INVENTORY", show_default=False, help="Only reports of this inventory."
        ),
    ] = None,
    scheduled: Annotated[
        bool | None,
        typer.Option(
            "--scheduled/--on-demand", show_default=False, help="Only runs of schedules, or only on-demand reports."
        ),
    ] = None,
    search: Annotated[
        str | None,
        typer.Option(
            "--search", "-s", show_default=False, help="Matches the title, the description and the queries' names."
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the reports you can see, newest first."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    reports = get_state(ctx).client.reports
    filters: dict[str, Any] = {
        "status": status.report_status if status is not None else None,
        "template": template.value if template is not None else None,
        "report_format": report_format.api_value if report_format is not None else None,
        "inventory": inventories.parse(inventory),
        "scheduled": scheduled,
        "search": search,
    }
    listing = Listing(lambda page, size: reports.list(page=page, size=size, **filters), window)
    shown = out.rows((record(report) for report in listing), COLUMNS)
    mention_more(out, listing.total, shown, "reports", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs reports get 42\n")
def get_report(ctx: typer.Context, report_id: ReportArgument, output: OutputOption = None) -> None:
    """Show a report and its files."""
    Output.choose(output).object(record(get_state(ctx).client.reports.get(report_id)))


# -- Making ---------------------------------------------------------------------------------------------------------


@app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs reports create -t "Linux servers" --format csv --query 'OS.Type = Linux' -f Hostname,IpAddresses --wait
  octoxlabs reports create -t "Weekly" --format pdf --query-id 68d3dcf0-d6fd --dashboard 3 --wait -O reports/
  octoxlabs reports create -t "By OS" --format xlsx --template group_by --group-by OS.Type --query ''
  octoxlabs reports create -t "Health" --format pdf --template health_check --wait -O health.zip
  octoxlabs reports create -t "CBOM" --format json --template cbom --wait -O -  > cbom.zip
  octoxlabs reports create -t "PQC only" --format json --template cbom -i pqc --wait -O .

Templates allow some formats: query_report, adapter_by_device and vulnerability_by_device make PDF, CSV or XLSX;
software_by_device, device_by_software and group_by make XLSX; vulnerable_software_by_device makes CSV or XLSX;
health_check makes PDF (administrators only); cbom makes CycloneDX JSON. CSV and XLSX need a query.
A report downloads as a zip of its files.

A cbom holds the PQC Inventory and the certificates; -i pqc or -i certificates limits it to one. -q can name saved
queries of both: each filters only its own inventory, and an inventory without a query comes whole. --query filters
the first inventory chosen: PQC, unless only certificates are.
""",
)
def create_report(
    ctx: typer.Context,
    title: TitleOption,
    report_format: FormatOption,
    template: TemplateOption = Template.QUERY_REPORT,
    query_id: QueryIdOption = None,
    query: QueryOption = None,
    dashboard: DashboardOption = None,
    inventory: InventoryOption = None,
    field: FieldOption = None,
    group_by: GroupByOption = None,
    discovery: Annotated[
        int | None,
        typer.Option(metavar="ID", show_default=False, help="The discovery to read; the last by default."),
    ] = None,
    description: DescriptionOption = None,
    logo: LogoOption = False,
    mail_to: MailToOption = None,
    mail_cc: MailCcOption = None,
    mail_subject: MailSubjectOption = None,
    mail_body: MailBodyOption = None,
    wait: Annotated[
        bool, typer.Option("--wait", help="Wait for the report; exit code 11 when it fails or is made in part.")
    ] = False,
    file: FileOption = None,
    force: ForceOption = False,
    interval: IntervalOption = 2,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Make a report now. It is made in the background: --wait for it, and -O saves it."""
    out = Output.choose(output)
    if file is not None and not wait:
        raise typer.BadParameter("saving the report needs --wait", param_hint="--file")
    content = _content(
        report_format=report_format,
        template=template,
        query_id=query_id,
        query=query,
        dashboard=dashboard,
        inventory=inventory,
        field=field,
        group_by=group_by,
        description=description,
        logo=logo,
        mail_to=mail_to,
        mail_cc=mail_cc,
        mail_subject=mail_subject,
        mail_body=mail_body,
    )
    client = get_state(ctx).client
    report = client.reports.create(title, discovery_id=discovery, **content)
    if not wait:
        out.object(record(report), summary=f"Making report {report.id}: {report.title}")
        out.message(f"Wait for it with: octoxlabs reports wait {report.id} -O .")
        return
    out.message(f"Making report {report.id}")
    _wait(out, client, report.id, interval=interval, timeout=wait_timeout, file=file, force=force)


@app.command(
    "wait",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs reports wait 42\n  octoxlabs reports wait 42 -O reports/\n",
)
def wait_for_report(
    ctx: typer.Context,
    report_id: ReportArgument,
    file: FileOption = None,
    force: ForceOption = False,
    interval: IntervalOption = 2,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Wait for a report to be made, and show it; -O saves it. Exit code 11 when it fails or is made in part."""
    out = Output.choose(output)
    _wait(out, get_state(ctx).client, report_id, interval=interval, timeout=wait_timeout, file=file, force=force)


def _wait(
    out: Output,
    client: OctoxLabs,
    report_id: int,
    *,
    interval: float,
    timeout: float | None,
    file: Path | None,
    force: bool,
) -> None:
    with out.progress(f"Report {report_id}: processing") as progress:
        try:
            report = client.reports.wait(
                report_id,
                interval=interval,
                timeout=timeout,
                on_update=lambda current: progress.update(f"Report {current.id}: {_status_name(current.status)}"),
            )
        except WaitTimeoutError as error:
            raise CLIError(
                str(error),
                exit_code=ExitCode.WAIT_TIMEOUT,
                hint=f"It goes on on the server. Wait again with: octoxlabs reports wait {report_id}",
            ) from error
    if file is not None and report.status in (ReportStatus.DONE, ReportStatus.PARTIALLY_SUCCESS):
        _save(out, client, report_id, file, force=force)
    if str(file) != "-":
        out.object(record(report), summary=f"Report {report.id}: {_status_name(report.status)}")
    if report.status is not ReportStatus.DONE:
        raise CLIError(
            f"Report {report_id} ended with the status {_status_name(report.status)}",
            exit_code=ExitCode.JOB_FAILED,
            hint="The files that were made can be downloaded; the platform's logs say what failed."
            if report.status is ReportStatus.PARTIALLY_SUCCESS
            else "The platform's logs say what failed.",
        )


# -- Downloading and deleting ---------------------------------------------------------------------------------------


@app.command(
    "download",
    epilog="""[bold]Examples[/bold]

  octoxlabs reports download 42
  octoxlabs reports download 42 -O reports/
  octoxlabs reports download 42 -O linux.zip --force
  octoxlabs reports download 42 -O - | unzip -p - '*.csv'
  octoxlabs reports download 42 43 44 --wait -O reports/

Several reports download as one zip of their files. Reports that are not made yet are left out, with a warning;
--wait waits for them first. Exit code 11 when one of them failed or was made in part.
""",
)
def download_report(
    ctx: typer.Context,
    report_ids: Annotated[list[int], typer.Argument(metavar="ID...", help="The reports' ids.")],
    wait: Annotated[bool, typer.Option("--wait", help="Wait for the reports that are still being made.")] = False,
    file: FileOption = None,
    force: ForceOption = False,
    interval: IntervalOption = 2,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Save the file of a report, a zip of the files it made, or one zip of several reports' files."""
    out = Output.choose(output)
    client = get_state(ctx).client
    ids = list(dict.fromkeys(report_ids))
    if len(ids) == 1 and not wait:
        _save(out, client, ids[0], file or Path(), force=force)
        return
    reports = [_finished(out, client, report_id, interval=interval, timeout=wait_timeout) if wait
               else client.reports.get(report_id) for report_id in ids]  # fmt: skip
    ready = [report for report in reports if report.status in (ReportStatus.DONE, ReportStatus.PARTIALLY_SUCCESS)]
    for report in reports:
        if report not in ready:
            out.warning(f"Report {report.id} is {_status_name(report.status)}; it is left out")
    if not ready:
        raise CLIError(
            "None of the reports has a file yet",
            exit_code=ExitCode.JOB_FAILED if wait else ExitCode.NOT_FOUND,
            hint=None if wait else "Wait for them with --wait.",
        )
    if len(ready) == 1:
        _save(out, client, ready[0].id, file or Path(), force=force)
    else:
        _save_many(out, client, [report.id for report in ready], file or Path(), force=force)
    unfinished = [report for report in reports if report.status is not ReportStatus.DONE]
    if wait and unfinished:
        names = ", ".join(f"{report.id} ({_status_name(report.status)})" for report in unfinished)
        raise CLIError(f"Not every report was made: {names}", exit_code=ExitCode.JOB_FAILED)


def _finished(out: Output, client: OctoxLabs, report_id: int, *, interval: float, timeout: float | None) -> Report:
    with out.progress(f"Report {report_id}: waiting") as progress:
        try:
            return client.reports.wait(
                report_id,
                interval=interval,
                timeout=timeout,
                on_update=lambda current: progress.update(f"Report {current.id}: {_status_name(current.status)}"),
            )
        except WaitTimeoutError as error:
            raise CLIError(
                str(error),
                exit_code=ExitCode.WAIT_TIMEOUT,
                hint=f"It goes on on the server. Wait again with: octoxlabs reports wait {report_id}",
            ) from error


def _save_many(out: Output, client: OctoxLabs, report_ids: list[int], file: Path, *, force: bool) -> None:
    described = ", ".join(map(str, report_ids))
    if str(file) == "-":
        if sys.stdout.isatty():
            raise CLIError(
                "Reports download as a zip file; it is not written to a terminal",
                exit_code=ExitCode.USAGE,
                hint="Redirect standard output to a file or a program, or give -O a path.",
            )
        sys.stdout.flush()
        client.reports.download_many_to(report_ids, sys.stdout.buffer)
        sys.stdout.buffer.flush()
        return
    try:
        path = client.reports.download_many(report_ids, file, overwrite=force)
    except FileExistsError as error:
        raise CLIError(
            f"{error.filename} is there already",
            exit_code=ExitCode.USAGE,
            hint="Pass --force to replace it, or give -O another path.",
        ) from None
    except OSError as error:
        raise CLIError(
            f"Could not save reports {described} to {file}: {error.strerror or error}",
            hint="Give -O a path you can write to.",
        ) from None
    out.message(f"Saved reports {described} to {path}")


def _save(out: Output, client: OctoxLabs, report_id: int, file: Path, *, force: bool) -> None:
    if str(file) == "-":
        if sys.stdout.isatty():
            raise CLIError(
                "A report is a zip file; it is not written to a terminal",
                exit_code=ExitCode.USAGE,
                hint="Redirect standard output to a file or a program, or give -O a path.",
            )
        sys.stdout.flush()
        client.reports.download_to(report_id, sys.stdout.buffer)
        sys.stdout.buffer.flush()
        return
    try:
        path = client.reports.download(report_id, file, overwrite=force)
    except FileExistsError as error:
        raise CLIError(
            f"{error.filename} is there already",
            exit_code=ExitCode.USAGE,
            hint="Pass --force to replace it, or give -O another path.",
        ) from None
    except OSError as error:
        raise CLIError(
            f"Could not save report {report_id} to {file}: {error.strerror or error}",
            hint="Give -O a path you can write to.",
        ) from None
    out.message(f"Saved report {report_id} to {path}")


@app.command(
    "delete",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs reports delete 42\n  octoxlabs reports delete 42 43 --yes\n\n"
    "A schedule's initial report cannot be deleted; delete the schedule in the web interface.\n",
)
def delete_reports(
    ctx: typer.Context,
    report_ids: Annotated[list[int], typer.Argument(metavar="ID", help="The reports' ids.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete reports and their files."""
    out = Output.choose(output)
    reports = get_state(ctx).client.reports
    found = [reports.get(report_id) for report_id in dict.fromkeys(report_ids)]
    described = "; ".join(f"{report.id} ({report.title})" for report in found)
    confirm(f"Delete the report{'s' if len(found) > 1 else ''} {described}?", yes=yes, action="Deleting reports")
    for report in found:
        reports.delete(report.id)
    ids = [report.id for report in found]
    out.object({"deleted": ids}, summary=f"Deleted {', '.join(map(str, ids))}")


# -- Schedules ------------------------------------------------------------------------------------------------------


def schedule_record(schedule: ReportSchedule) -> dict[str, Any]:
    days = ",".join(DAY_NAMES[day] for day in schedule.days if 0 <= day < len(DAY_NAMES))
    at = schedule.at.strftime("%H:%M") if schedule.at else ""
    when = {
        "monthly": f"first {days} of the month at {at}",
        "interval_weeks": f"every {schedule.interval_weeks} weeks on {days} at {at}",
    }.get(schedule.schedule_type, f"{days} at {at}")
    return {
        "id": schedule.id,
        "name": schedule.name,
        "enabled": schedule.enabled,
        "when": when.strip(),
        "schedule_type": schedule.schedule_type,
        "days": schedule.days,
        "at": at or None,
        "interval_weeks": schedule.interval_weeks,
        "initial_report": schedule.initial_report_id,
        "queries": schedule.query_names,
        "dashboards": schedule.dashboard_names,
        "sent_via_email": schedule.sent_via_email,
        "created_by": schedule.created_by,
    }


@schedules_app.command(
    "list",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs reports schedules list\n"
    "  octoxlabs reports schedules list -s weekly\n",
)
def list_schedules(
    ctx: typer.Context,
    search: Annotated[
        str | None, typer.Option("--search", "-s", show_default=False, help="Matches the name and the queries.")
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the report schedules. The runs of a schedule are listed by: octoxlabs reports list --scheduled"""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    schedules = get_state(ctx).client.report_schedules
    listing = Listing(lambda page, size: schedules.list(search=search, page=page, size=size), window)
    shown = out.rows((schedule_record(schedule) for schedule in listing), SCHEDULE_COLUMNS)
    mention_more(out, listing.total, shown, "schedules", window)


@schedules_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs reports schedules get 3\n")
def get_schedule(
    ctx: typer.Context,
    schedule_id: Annotated[int, typer.Argument(metavar="ID", help="The schedule's id.")],
    output: OutputOption = None,
) -> None:
    """Show a report schedule."""
    Output.choose(output).object(schedule_record(get_state(ctx).client.report_schedules.get(schedule_id)))


ScheduleArgument = Annotated[int, typer.Argument(metavar="ID", help="The schedule's id.")]
WeeklyOption = Annotated[
    str | None,
    typer.Option(
        "--weekly",
        metavar="DAYS",
        show_default=False,
        help="Run on these days of each week: mon,thu, weekdays, weekends or daily.",
    ),
]
EveryOption = Annotated[
    int | None,
    typer.Option(
        "--every-weeks", metavar="N", min=1, show_default=False, help="Run every N weeks, on the day of --on."
    ),
]
OnOption = Annotated[
    str | None, typer.Option("--on", metavar="DAY", show_default=False, help="The day --every-weeks runs on.")
]
MonthlyOption = Annotated[
    str | None,
    typer.Option(
        "--monthly",
        metavar="DAY",
        show_default=False,
        help="Run on the first of this day of each month, such as mon for the first Monday.",
    ),
]
ScheduleAtOption = Annotated[
    str | None, typer.Option("--at", metavar="HH:MM", show_default=False, help="The time, in the server's time zone.")
]


def _one_day(value: str, option: str) -> int:
    try:
        days = parse_days(value.removeprefix("first-"))
    except typer.BadParameter as error:
        raise typer.BadParameter(error.message, param_hint=option) from None
    if len(days) != 1:
        raise typer.BadParameter(f"{value} is more than one day; give one", param_hint=option)
    return days[0]


def _timing(weekly: str | None, every_weeks: int | None, on: str | None, monthly: str | None) -> dict[str, Any]:
    """How often a schedule runs, as the SDK takes it; empty when none of the options is given."""
    if sum(value is not None for value in (weekly, every_weeks, monthly)) > 1:
        raise typer.BadParameter("give one of --weekly, --every-weeks and --monthly", param_hint="--weekly")
    if on is not None and every_weeks is None:
        raise typer.BadParameter("--on goes with --every-weeks", param_hint="--on")
    if weekly is not None:
        try:
            return {"days": parse_days(weekly), "every_weeks": None, "monthly": False}
        except typer.BadParameter as error:
            raise typer.BadParameter(error.message, param_hint="--weekly") from None
    if every_weeks is not None:
        if on is None:
            raise typer.BadParameter("--every-weeks needs --on DAY", param_hint="--on")
        return {"days": [_one_day(on, "--on")], "every_weeks": every_weeks, "monthly": False}
    if monthly is not None:
        return {"days": [_one_day(monthly, "--monthly")], "every_weeks": None, "monthly": True}
    return {}


def _schedule_at(value: str | None) -> Any:
    if value is None:
        return None
    try:
        return parse_at(value)
    except typer.BadParameter as error:
        raise typer.BadParameter(error.message, param_hint="--at") from None


@schedules_app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs reports schedules create -t "Linux servers" --format csv --query 'OS.Type = Linux' \\
      --weekly mon,thu --at 09:00 --to soc@example.com
  octoxlabs reports schedules create -t "Fortnightly" --format pdf --dashboard 3 --every-weeks 2 --on mon --at 07:30
  octoxlabs reports schedules create -t "Monthly CBOM" --format json --template cbom --monthly mon --at 06:00

The schedule makes its initial report at once; each run copies it, reading the most recent discovery. The report
options are those of "reports create".
""",
)
def create_schedule(
    ctx: typer.Context,
    title: TitleOption,
    report_format: FormatOption,
    at: Annotated[str, typer.Option("--at", metavar="HH:MM", help="The time, in the server's time zone.")],
    weekly: WeeklyOption = None,
    every_weeks: EveryOption = None,
    on: OnOption = None,
    monthly: MonthlyOption = None,
    name: Annotated[
        str | None, typer.Option(show_default=False, help="The schedule's name; the title by default.")
    ] = None,
    template: TemplateOption = Template.QUERY_REPORT,
    query_id: QueryIdOption = None,
    query: QueryOption = None,
    dashboard: DashboardOption = None,
    inventory: InventoryOption = None,
    field: FieldOption = None,
    group_by: GroupByOption = None,
    description: DescriptionOption = None,
    logo: LogoOption = False,
    mail_to: MailToOption = None,
    mail_cc: MailCcOption = None,
    mail_subject: MailSubjectOption = None,
    mail_body: MailBodyOption = None,
    output: OutputOption = None,
) -> None:
    """Schedule a report: weekly on some days, every few weeks, or on the first of a weekday each month."""
    out = Output.choose(output)
    timing = _timing(weekly, every_weeks, on, monthly)
    if not timing:
        raise typer.BadParameter(
            "give --weekly DAYS, --every-weeks N --on DAY, or --monthly DAY", param_hint="--weekly"
        )
    content = _content(
        report_format=report_format,
        template=template,
        query_id=query_id,
        query=query,
        dashboard=dashboard,
        inventory=inventory,
        field=field,
        group_by=group_by,
        description=description,
        logo=logo,
        mail_to=mail_to,
        mail_cc=mail_cc,
        mail_subject=mail_subject,
        mail_body=mail_body,
    )
    schedule = get_state(ctx).client.report_schedules.create(
        title, at=_schedule_at(at), name=name, **timing, **content
    )
    out.object(schedule_record(schedule), summary=f"Scheduled {schedule.id}: {schedule.name}")
    out.message(
        f"Its initial report {schedule.initial_report_id} is being made now; "
        f"its runs are listed by: octoxlabs reports schedules runs {schedule.id}"
    )


@schedules_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs reports schedules update 3 --at 07:00
  octoxlabs reports schedules update 3 --weekly weekdays
  octoxlabs reports schedules update 3 --monthly mon --name "Monthly Linux"

Only what is given changes. What the runs make is the initial report's; change it in the web interface.
""",
)
def update_schedule(
    ctx: typer.Context,
    schedule_id: ScheduleArgument,
    name: Annotated[str | None, typer.Option(show_default=False, help="A new name.")] = None,
    at: ScheduleAtOption = None,
    weekly: WeeklyOption = None,
    every_weeks: EveryOption = None,
    on: OnOption = None,
    monthly: MonthlyOption = None,
    output: OutputOption = None,
) -> None:
    """Change a schedule's name, or when it runs."""
    out = Output.choose(output)
    timing = _timing(weekly, every_weeks, on, monthly)
    if name is None and at is None and not timing:
        raise typer.BadParameter("give at least one thing to change, such as --at or --weekly")
    schedule = get_state(ctx).client.report_schedules.update(schedule_id, name=name, at=_schedule_at(at), **timing)
    out.object(schedule_record(schedule))


def _set_enabled(ctx: typer.Context, schedule_ids: list[int], output: OutputOption, *, enabled: bool) -> None:
    out = Output.choose(output)
    schedules = get_state(ctx).client.report_schedules
    ids = list(dict.fromkeys(schedule_ids))
    for schedule_id in ids:
        schedules.update(schedule_id, enabled=enabled)
    verb = "Enabled" if enabled else "Disabled"
    out.object({"enabled": enabled, "schedules": ids}, summary=f"{verb} {', '.join(map(str, ids))}")


ScheduleIds = Annotated[list[int], typer.Argument(metavar="ID...", help="The schedules' ids.")]


@schedules_app.command("enable", epilog="[bold]Examples[/bold]\n\n  octoxlabs reports schedules enable 3 4\n")
def enable_schedules(ctx: typer.Context, schedule_ids: ScheduleIds, output: OutputOption = None) -> None:
    """Enable schedules, so that they run again."""
    _set_enabled(ctx, schedule_ids, output, enabled=True)


@schedules_app.command("disable", epilog="[bold]Examples[/bold]\n\n  octoxlabs reports schedules disable 3\n")
def disable_schedules(ctx: typer.Context, schedule_ids: ScheduleIds, output: OutputOption = None) -> None:
    """Disable schedules: they stop running, and keep their settings."""
    _set_enabled(ctx, schedule_ids, output, enabled=False)


@schedules_app.command(
    "delete",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs reports schedules delete 3\n"
    "  octoxlabs reports schedules delete 3 4 --yes\n\nThe reports a schedule made stay.\n",
)
def delete_schedules(
    ctx: typer.Context,
    schedule_ids: ScheduleIds,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete schedules, with their initial reports."""
    out = Output.choose(output)
    schedules = get_state(ctx).client.report_schedules
    found = [schedules.get(schedule_id) for schedule_id in dict.fromkeys(schedule_ids)]
    described = "; ".join(f"{schedule.id} ({schedule.name})" for schedule in found)
    confirm(f"Delete the schedule{'s' if len(found) > 1 else ''} {described}?", yes=yes, action="Deleting schedules")
    for schedule in found:
        schedules.delete(schedule.id)
    ids = [schedule.id for schedule in found]
    out.object({"deleted": ids}, summary=f"Deleted {', '.join(map(str, ids))}")


@schedules_app.command(
    "runs",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs reports schedules runs 3\n"
    "  octoxlabs reports schedules runs 3 --limit 1   # the newest\n",
)
def list_runs(
    ctx: typer.Context,
    schedule_id: ScheduleArgument,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List a schedule's reports, newest first: its runs, and its initial report."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    reports = get_state(ctx).client.reports
    listing = Listing(lambda page, size: reports.list(schedule_id=schedule_id, page=page, size=size), window)
    shown = out.rows((record(report) for report in listing), COLUMNS)
    mention_more(out, listing.total, shown, "reports", window)
