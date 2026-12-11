"""``octoxlabs export`` and ``octoxlabs import``: move settings between installations as JSON files."""

from __future__ import annotations

import json
import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, cast

import typer
from octoxlabs import OctoxLabs, WaitTimeoutError
from octoxlabs.models import ImportJob
from octoxlabs.resources.transfers import MAX_IMPORT_SIZE, check_export, query_ids_in

from octoxlabs_cli.commands._options import IntervalOption, OutputOption, WaitTimeoutOption, split_commas
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.output import Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state


class ExportType(StrEnum):
    """The kinds of records that can be exported; the SDK's ``EXPORT_TYPES``, with dashes."""

    DASHBOARDS = "dashboards"
    QUERIES = "queries"
    WORKFLOWS = "workflows"
    PROFILES = "profiles"
    POLICIES = "policies"
    REPORT_SCHEDULES = "report-schedules"
    TAGS = "tags"
    NOTES = "notes"
    GROUPS = "groups"
    USERS = "users"


EXPORT_EPILOG = """[bold]Examples[/bold]

  octoxlabs export queries
  octoxlabs export dashboards --id 3 --id 7 -O dashboards.json
  octoxlabs export queries --with-asset-ids -O - | jq '.results | length'

Kinds: dashboards, queries, workflows, profiles, policies, report-schedules, tags, notes, groups and users. Without
--id every record of the kind is exported. Import the file elsewhere with: octoxlabs import FILE
"""

IMPORT_EPILOG = """[bold]Examples[/bold]

  octoxlabs import queries.json --preview      # what it would do; imports nothing
  octoxlabs import queries.json --wait
  octoxlabs import queries.json --yes          # no question about replacing saved queries
  octoxlabs import --status 1a2b3c --wait

The records are created in the background. A saved query whose id is here already is replaced with the file's
version, so the command asks first; without a terminal it needs --yes. With --wait, exit code 11 when the import
failed or some records were not created. Files up to 50 MB.
"""


def _kind(value: ExportType) -> str:
    return str(value.value).replace("-", "_")


def export(
    ctx: typer.Context,
    kind: Annotated[ExportType, typer.Argument(metavar="KIND", case_sensitive=False, help="What to export.")],
    record_id: Annotated[
        list[str] | None,
        typer.Option(
            "--id", metavar="ID", show_default=False, help="Only this record. Repeat it, or separate ids with commas."
        ),
    ] = None,
    with_asset_ids: Annotated[
        bool, typer.Option("--with-asset-ids", help="Keep the records tags were attached to by hand.")
    ] = False,
    tags: Annotated[bool, typer.Option("--tags/--no-tags", help="Keep the tags of saved queries.")] = True,
    file: Annotated[
        Path | None,
        typer.Option(
            "--file",
            "-O",
            metavar="PATH",
            show_default=False,
            help="Where to save it: a directory (the current one by default) or a file name; - writes it to "
            "standard output.",
        ),
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Replace a file that is there already.")] = False,
    output: OutputOption = None,
) -> None:
    """Export records of a kind as a JSON file, to import elsewhere."""
    out = Output.choose(output)
    exports = get_state(ctx).client.export_import
    ids: list[int | str] = [int(value) if value.isdigit() else value for value in split_commas(record_id) or ()]
    options: dict[str, Any] = {"ids": ids or None, "include_asset_ids": with_asset_ids, "include_tags": tags}
    if str(file) == "-":
        sys.stdout.flush()
        exports.export_to(_kind(kind), sys.stdout.buffer, **options)
        sys.stdout.buffer.flush()
        return
    try:
        path = exports.export_file(_kind(kind), file or Path(), overwrite=force, **options)
    except FileExistsError as error:
        raise CLIError(
            f"{error.filename} is there already",
            exit_code=ExitCode.USAGE,
            hint="Pass --force to replace it, or give -O another path.",
        ) from None
    except OSError as error:
        raise CLIError(
            f"Could not save the export to {file}: {error.strerror or error}", hint="Give -O a path you can write to."
        ) from None
    count = len(json.loads(path.read_bytes()).get("results") or [])
    out.object(
        {"kind": kind.value, "count": count, "file": str(path)},
        summary=f"Exported {kind.value} ({_records(count)}) to {path}",
    )


def job_record(job: ImportJob) -> dict[str, Any]:
    inactive = {} if job.inactive_users is None else {"inactive_users": job.inactive_users}
    return {
        "job_id": job.id,
        "status": job.status,
        "phase": job.phase,
        "total": job.total,
        "processed": job.processed,
        "successful": job.successful,
        "failed": job.failed,
        "progress": job.progress,
        "errors": job.errors,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        **inactive,
    }


def _read(file: Path) -> tuple[bytes, dict[str, Any]]:
    try:
        content = sys.stdin.buffer.read() if str(file) == "-" else file.read_bytes()
    except OSError as error:
        raise CLIError(f"Could not read {file}: {error.strerror or error}", exit_code=ExitCode.USAGE) from None
    if len(content) > MAX_IMPORT_SIZE:
        raise typer.BadParameter("the file is larger than 50 MB, which the server takes", param_hint="FILE")
    try:
        return content, check_export(json.loads(content))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise typer.BadParameter(f"{file} is not a JSON file: {error}", param_hint="FILE") from None
    except ValueError as error:
        raise typer.BadParameter(f"{file} is not an export: {error}", param_hint="FILE") from None


def _replaced_queries(client: OctoxLabs, data: dict[str, Any]) -> list[dict[str, str]]:
    """The saved queries in the file that the installation has already, which the import replaces."""
    ids = query_ids_in(data)
    if not ids:
        return []
    return [{"id": query.id, "name": query.name} for query in client.queries.iter() if query.id in ids]


def import_(
    ctx: typer.Context,
    file: Annotated[
        Path | None, typer.Argument(metavar="FILE", show_default=False, help="An export file; - reads standard input.")
    ] = None,
    status: Annotated[
        str | None,
        typer.Option("--status", metavar="JOB_ID", show_default=False, help="Show an import started earlier."),
    ] = None,
    preview: Annotated[
        bool, typer.Option("--preview", help="Show what the import would do, and import nothing.")
    ] = False,
    wait: Annotated[bool, typer.Option("--wait", help="Wait for the import to end.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Replace saved queries without asking first.")] = False,
    interval: IntervalOption = 2,
    wait_timeout: WaitTimeoutOption = None,
    output: OutputOption = None,
) -> None:
    """Import an export file: create its records here, in the background."""
    out = Output.choose(output)
    if (file is None) == (status is None):
        raise typer.BadParameter("give a FILE to import, or --status JOB_ID", param_hint="FILE")
    client = get_state(ctx).client
    if file is None:
        job = client.export_import.import_status(cast("str", status))
        _follow(out, client, job, wait=wait, interval=interval, timeout=wait_timeout)
        return
    content, data = _read(file)
    kind = str(data["export_type"]).replace("_", "-")
    replaced = _replaced_queries(client, data)
    count = len(data["results"])
    summary = {
        "kind": kind,
        "count": count,
        "size": len(content),
        "replaces_queries": replaced,
    }
    if preview:
        out.object(summary, summary=_describe(summary))
        return
    if replaced:
        names = ", ".join(query["name"] for query in replaced[:5]) + (", …" if len(replaced) > 5 else "")
        confirm(
            f"Importing replaces {len(replaced)} saved quer{'ies' if len(replaced) != 1 else 'y'} here: {names}. "
            "Go on?",
            yes=yes,
            action="Replacing saved queries",
        )
    name = file.name if str(file) != "-" else "import.json"
    with out.progress(f"Uploading {name}") as progress:
        job = client.export_import.import_data(
            data,
            filename=name if name.endswith(".json") else f"{name}.json",
            on_upload=lambda sent, total: progress.update(f"Uploading {name}: {sent * 100 // total}%"),
        )
    out.message(f"Importing {kind} ({_records(count)}): job {job.id}")
    _follow(out, client, job, wait=wait, interval=interval, timeout=wait_timeout)


def _records(count: int) -> str:
    return f"{count} record{'' if count == 1 else 's'}"


def _describe(summary: dict[str, Any]) -> str:
    text = f"{summary['kind']}: {_records(summary['count'])}, {summary['size']:,} bytes"
    replaced = summary["replaces_queries"]
    if replaced:
        text += f"; replaces {len(replaced)} saved quer{'ies' if len(replaced) != 1 else 'y'} here"
    return text


def _follow(
    out: Output, client: OctoxLabs, job: ImportJob, *, wait: bool, interval: float, timeout: float | None
) -> None:
    if wait and not job.is_finished:
        with out.progress(f"Import {job.id}: {job.status}") as progress:
            try:
                job = client.export_import.wait_import(
                    job.id,
                    interval=interval,
                    timeout=timeout,
                    on_update=lambda current: progress.update(
                        f"Import {current.id}: {current.status}, {current.processed} of {current.total}"
                    ),
                )
            except WaitTimeoutError as error:
                raise CLIError(
                    str(error),
                    exit_code=ExitCode.WAIT_TIMEOUT,
                    hint=f"It goes on on the server. Wait again with: octoxlabs import --status {job.id} --wait",
                ) from error
    out.object(job_record(job), summary=f"Import {job.id}: {job.status}, {job.successful} of {job.total} created")
    if not job.is_finished:
        out.message(f"Follow it with: octoxlabs import --status {job.id} --wait")
        return
    if job.inactive_users:
        out.warning(
            f"{job.inactive_users} imported {'user is' if job.inactive_users == 1 else 'users are'} inactive: users "
            "imported with an API token cannot sign in until an administrator activates them in the web interface."
        )
    if job.status == "failed" or job.failed:
        raise CLIError(
            f"Import {job.id} {'failed' if job.status == 'failed' else f'did not create {job.failed} records'}"
            + (f": {job.errors[0]}" if job.errors else ""),
            exit_code=ExitCode.JOB_FAILED,
            hint="The errors field lists why, for the first 50 records." if job.errors else None,
        )
