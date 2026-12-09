"""``octoxlabs cases items`` and ``octoxlabs cases comments``: what a case tracks, and what people say about it."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs.models import CaseComment, CaseItem

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.cases import lookup
from octoxlabs_cli.commands.cases.cases import CaseArgument, SourceInventory
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.richtext import HtmlOption, rich_text, to_text
from octoxlabs_cli.state import get_state

items_app = typer.Typer(
    name="items",
    help="The records a case tracks: a device, or a vulnerability on a device.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
comments_app = typer.Typer(
    name="comments", help="Comments on a case, in threads.", no_args_is_help=True, rich_markup_mode="rich"
)

ITEM_COLUMNS = (
    Column("id", "Id"),
    Column("record", "Record"),
    Column("vulnerability", "Vulnerability"),
    Column("status", "Status"),
    Column("owner", "Owner"),
    Column("resolved_at", "Resolved"),
)
COMMENT_COLUMNS = (
    Column("id", "Id"),
    Column("reply_to", "Reply to"),
    Column("author", "Author"),
    Column("created_at", "When"),
    Column("body", "Comment"),
)
ItemsArgument = Annotated[
    list[str], typer.Argument(metavar="ITEM", help="Items by id, or by the record they track: a hostname or a CVE.")
]


def item_record(item: CaseItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "record": item.display_name or item.primary_key,
        "primary_key": item.primary_key,
        "vulnerability": item.source_key or item.finding_title or None,
        "status": "resolved" if item.is_resolved else "missing" if item.missing_since else "open",
        "owner": item.owner or item.owner_group,
        "resolved_at": item.resolved_at,
        "resolved_by": item.resolved_by.name if item.resolved_by else None,
        "missing_since": item.missing_since,
    }


@items_app.command(
    "list",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases items list OCM-12\n"
    "  octoxlabs cases items list OCM-12 --open -s web\n  octoxlabs cases items list OCM-12 --all -o jsonl\n",
)
def list_items(
    ctx: typer.Context,
    case: CaseArgument,
    is_open: Annotated[
        bool | None, typer.Option("--open/--resolved", show_default=False, help="Only open, or only resolved, items.")
    ] = None,
    search: Annotated[
        str | None,
        typer.Option(
            "--search", "-s", show_default=False, help="Matches the record, the vulnerability and the owner."
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the records a case tracks."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    cases = get_state(ctx).client.cases
    resolved = None if is_open is None else not is_open
    listing = Listing(
        lambda page, size: cases.items(case, search=search, is_resolved=resolved, page=page, size=size), window
    )
    shown = out.rows((item_record(item) for item in listing), ITEM_COLUMNS)
    mention_more(out, listing.total, shown, "items", window)


@items_app.command(
    "add",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases items add OCM-12 web-03 web-04\n"
    "  octoxlabs cases items add OCM-12 CVE-2024-3094 --inventory vulnerabilities\n"
    "  octoxlabs devices search 'Hostname = db*' -f Hostname -o jsonl | octoxlabs cases items add OCM-12 -\n",
)
def add_items(
    ctx: typer.Context,
    case: CaseArgument,
    records: Annotated[
        list[str],
        typer.Argument(metavar="RECORD", help="Hostnames, or vulnerability ids; - reads them from standard input."),
    ],
    inventory: Annotated[
        SourceInventory, typer.Option(case_sensitive=False, help="What the records are: devices or vulnerabilities.")
    ] = SourceInventory.DEVICES,
    output: OutputOption = None,
) -> None:
    """Add records to a case. Records it already tracks are skipped."""
    out = Output.choose(output)
    ids = lookup.record_ids(records, inventory.inventory)
    added = get_state(ctx).client.cases.add_items(case, asset_ids=ids, inventory=inventory.inventory)
    out.object({"case": case, "added": added}, summary=f"Added {added} items to {case}")


def _change_items(ctx: typer.Context, case: str, items: list[str], *, resolved: bool, output: Any) -> None:
    out = Output.choose(output)
    client = get_state(ctx).client
    ids = lookup.item_ids(client, case, items)
    updated = client.cases.resolve_items(case, ids, resolved=resolved)
    verb = "Resolved" if resolved else "Reopened"
    out.object({"case": case, "updated": updated}, summary=f"{verb} {updated} items of {case}")


@items_app.command(
    "resolve",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases items resolve OCM-12 web-01\n"
    "  octoxlabs cases items resolve OCM-12 41 42\n\n"
    "Resolving every item moves an open case to verification.\n",
)
def resolve_items(ctx: typer.Context, case: CaseArgument, items: ItemsArgument, output: OutputOption = None) -> None:
    """Mark items resolved."""
    _change_items(ctx, case, items, resolved=True, output=output)


@items_app.command("reopen", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases items reopen OCM-12 web-01\n")
def reopen_items(ctx: typer.Context, case: CaseArgument, items: ItemsArgument, output: OutputOption = None) -> None:
    """Mark resolved items open again."""
    _change_items(ctx, case, items, resolved=False, output=output)


@items_app.command("remove", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases items remove OCM-12 web-01 --yes\n")
def remove_items(
    ctx: typer.Context,
    case: CaseArgument,
    items: ItemsArgument,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Remove without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Stop tracking items."""
    out = Output.choose(output)
    client = get_state(ctx).client
    ids = lookup.item_ids(client, case, items)
    confirm(f"Remove {len(ids)} items from {case}?", yes=yes, action="Removing items")
    removed = client.cases.remove_items(case, ids)
    out.object({"case": case, "removed": removed}, summary=f"Removed {removed} items from {case}")


# -- Comments -------------------------------------------------------------------------------------------------------


def comment_record(comment: CaseComment, *, text: bool) -> dict[str, Any]:
    return {
        "id": comment.id,
        "reply_to": comment.parent_id,
        "author": comment.author.name if comment.author else None,
        "created_at": comment.created_at,
        "updated_at": comment.updated_at,
        "body": to_text(comment.body) if text else comment.body,
        "thread_resolved": comment.thread_resolved,
    }


@comments_app.command(
    "list",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs cases comments list OCM-12\n"
    "  octoxlabs cases comments list OCM-12 -o json\n",
)
def list_comments(
    ctx: typer.Context,
    case: CaseArgument,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the comments on a case, oldest first; each thread is followed by its replies."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    cases = get_state(ctx).client.cases
    listing = Listing(lambda page, size: cases.comments(case, page=page, size=size), window)
    text = out.format is OutputFormat.TABLE
    threads = 0

    def rows() -> Iterator[dict[str, Any]]:
        nonlocal threads
        for thread in listing:
            threads += 1
            yield comment_record(thread, text=text)
            for reply in thread.replies:
                yield comment_record(reply, text=text)

    out.rows(rows(), COMMENT_COLUMNS)
    mention_more(out, listing.total, threads, "threads", window)


@comments_app.command(
    "add",
    epilog="""[bold]Examples[/bold]

  octoxlabs cases comments add OCM-12 "Rebooted; waiting for the next discovery."
  octoxlabs cases comments add OCM-12 --reply-to 41 "Confirmed."
  octoxlabs cases comments add OCM-12 --body-file notes.txt
  echo "<p>Patched <b>web-01</b></p>" | octoxlabs cases comments add OCM-12 --body-file - --html
""",
)
def add_comment(
    ctx: typer.Context,
    case: CaseArgument,
    body: Annotated[
        str | None, typer.Argument(metavar="TEXT", help="The comment, as plain text unless --html.")
    ] = None,
    body_file: Annotated[
        Path | None,
        typer.Option(
            "--body-file", metavar="FILE", show_default=False, help="Read the comment from this file; - reads stdin."
        ),
    ] = None,
    as_html: HtmlOption = False,
    reply_to: Annotated[
        int | None, typer.Option("--reply-to", metavar="ID", show_default=False, help="The comment to reply to.")
    ] = None,
    output: OutputOption = None,
) -> None:
    """Comment on a case, or reply to a comment. Commenting subscribes you to the case."""
    out = Output.choose(output)
    text = rich_text(body, body_file, as_html=as_html, option="TEXT", file_option="--body-file")
    if not text:
        raise typer.BadParameter("give the comment as TEXT or with --body-file")
    comment = get_state(ctx).client.cases.add_comment(case, text, parent_id=reply_to)
    out.object(comment_record(comment, text=False), summary=f"Commented on {case}: comment {comment.id}")


@comments_app.command("delete", epilog="[bold]Examples[/bold]\n\n  octoxlabs cases comments delete OCM-12 41 --yes\n")
def delete_comment(
    ctx: typer.Context,
    case: CaseArgument,
    comment_id: Annotated[int, typer.Argument(metavar="ID", help="The comment's id.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete one of your comments, with its replies."""
    out = Output.choose(output)
    confirm(f"Delete comment {comment_id} of {case} and its replies?", yes=yes, action="Deleting a comment")
    get_state(ctx).client.cases.delete_comment(case, comment_id)
    out.object({"case": case, "deleted": comment_id}, summary=f"Deleted comment {comment_id}")
