"""``octoxlabs reports``: make reports from queries or dashboards, wait for them and download them."""

from __future__ import annotations

import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs, WaitTimeoutError
from octoxlabs.models import Report, ReportSchedule, ReportStatus

from octoxlabs_cli import inventories
from octoxlabs_cli.commands._options import IntervalOption, OutputOption, WaitTimeoutOption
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
    help="Schedules that make a report again. Read-only here; manage them in the web interface.",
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
  octoxlabs reports create -t "CBOM" --format json --template cbom -i pqc --wait -O -  > cbom.zip

Templates allow some formats: query_report, adapter_by_device and vulnerability_by_device make PDF, CSV or XLSX;
software_by_device, device_by_software and group_by make XLSX; vulnerable_software_by_device makes CSV or XLSX;
health_check makes PDF (administrators only); cbom makes CycloneDX JSON of PQC records. CSV and XLSX need a query.
A report downloads as a zip of its files.
""",
)
def create_report(
    ctx: typer.Context,
    title: Annotated[str, typer.Option("--title", "-t", show_default=False, help="The report's title.")],
    report_format: Annotated[
        Format, typer.Option("--format", case_sensitive=False, show_default=False, help="csv, pdf, xlsx or json.")
    ],
    template: Annotated[
        Template, typer.Option(case_sensitive=False, help="What the report holds; see below.")
    ] = Template.QUERY_REPORT,
    query_id: Annotated[
        list[str] | None,
        typer.Option("--query-id", "-q", metavar="ID", show_default=False, help="A saved query. Repeat it."),
    ] = None,
    query: Annotated[str | None, typer.Option(show_default=False, help="A query; '' matches every record.")] = None,
    dashboard: Annotated[
        list[int] | None,
        typer.Option(metavar="ID", show_default=False, help="A dashboard to put in a PDF. Repeat it."),
    ] = None,
    inventory: Annotated[
        str | None,
        typer.Option(
            "--inventory",
            "-i",
            metavar="INVENTORY",
            show_default=False,
            help="The inventory; devices by default.",
        ),
    ] = None,
    field: Annotated[
        list[str] | None,
        typer.Option(
            "--field", "-f", metavar="FIELD", show_default=False, help="A field of the records; comma-separated."
        ),
    ] = None,
    group_by: Annotated[
        str | None, typer.Option(metavar="FIELD", show_default=False, help="The field group_by groups records by.")
    ] = None,
    discovery: Annotated[
        int | None,
        typer.Option(metavar="ID", show_default=False, help="The discovery to read; the last by default."),
    ] = None,
    description: Annotated[str | None, typer.Option(show_default=False, help="The report's description.")] = None,
    logo: Annotated[bool, typer.Option("--logo", help="Put your logo on a PDF.")] = False,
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
    if template is Template.GROUP_BY and not group_by:
        raise typer.BadParameter("the group_by template needs --group-by FIELD", param_hint="--group-by")
    fields = [name.strip() for value in field or () for name in value.split(",") if name.strip()]
    client = get_state(ctx).client
    report = client.reports.create(
        title,
        report_format=report_format.api_value,
        template=template.value,
        query_ids=query_id,
        query=query,
        dashboard_ids=dashboard,
        inventory=inventories.parse(inventory) or inventories.NAMES["devices"],
        fields=fields or None,
        discovery_id=discovery,
        description=description,
        options={"group_by_field": group_by} if group_by else None,
        include_logo=logo or None,
    )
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
""",
)
def download_report(
    ctx: typer.Context, report_id: ReportArgument, file: FileOption = None, force: ForceOption = False,
    output: OutputOption = None,
) -> None:  # fmt: skip
    """Save a report's file: a zip of the files it made."""
    out = Output.choose(output)
    _save(out, get_state(ctx).client, report_id, file or Path(), force=force)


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
