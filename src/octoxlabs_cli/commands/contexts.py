"""Tags, notes and owners of inventory records.

Every inventory has ``tags`` and ``notes`` commands for its records, built by :func:`record_tags_app` and
:func:`record_notes_app`, and devices have ``owner`` too, built by :func:`record_owner_app`; ``octoxlabs tags``
manages the tags themselves. A record is named by the id that the inventory's ``get`` takes, such as the hostname of
a device.
"""

# No "from __future__ import annotations": the commands are built in functions, and Typer must be able to resolve
# annotations that refer to their arguments.

from datetime import datetime
from typing import Annotated, Any

import typer
from octoxlabs import UNSET, NotFoundError, OctoxLabs
from octoxlabs.models import Note, Tag

from octoxlabs_cli import inventories
from octoxlabs_cli.commands import owners
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.inventories import InventorySpec
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

BACKGROUND = "Records show the change in searches a few seconds later."
OWNER_COLUMNS = (Column("record", "Record"), Column("owner", "Owner"), Column("team", "Team"))

TAG_COLUMNS = (
    Column("id", "ID"),
    Column("name", "Name"),
    Column("inventory", "Inventory"),
    Column("record_count", "Records"),
    Column("attached_count", "Attached"),
    Column("query_count", "Queries"),
    Column("expires_at", "Expires"),
)


def tag_record(tag: Tag) -> dict[str, Any]:
    """A tag as the commands show it."""
    return {
        "id": tag.id,
        "name": tag.name,
        "inventory": inventories.name_of(tag.inventory),
        "description": tag.description,
        "record_count": tag.asset_count,
        "attached_count": len(tag.asset_ids),
        "attached_to": tag.asset_ids,
        "query_count": tag.query_count,
        "expires_at": tag.expires_at,
    }


def note_record(note: Note) -> dict[str, Any]:
    """A note as the commands show it."""
    return {
        "id": note.id,
        "record": note.asset_id,
        "inventory": inventories.name_of(note.inventory),
        "text": note.text,
    }


def _records(record_ids: list[str], spec: InventorySpec) -> str:
    """Records for a sentence: the record's id when there is one, else how many there are."""
    return record_ids[0] if len(record_ids) == 1 else f"{len(record_ids)} {spec.name}"


def parse_expiry(value: str | None) -> datetime | None:
    """``--expires``: an ISO 8601 date or time, in the local time zone unless it names one."""
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        raise typer.BadParameter(
            f"{value!r} is not a date; write it as 2027-01-31 or 2027-01-31T18:00", param_hint="--expires"
        ) from None
    return moment if moment.tzinfo is not None else moment.astimezone()


TagNameOption = Annotated[str, typer.Option("--tag", "-t", metavar="NAME", help="The tag's name.")]
DescriptionOption = Annotated[
    str | None, typer.Option("--description", "-d", show_default=False, help="What the tag means.")
]
ExpiresOption = Annotated[
    str | None,
    typer.Option(
        "--expires",
        metavar="DATE",
        show_default=False,
        help="When the tag expires, as 2027-01-31 or 2027-01-31T18:00, in the local time zone.",
    ),
]
YesOption = Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")]


def record_tags_app(spec: InventorySpec) -> typer.Typer:
    """``octoxlabs <inventory> tags``: attach tags to records and take them off."""
    app = typer.Typer(
        name="tags",
        help=f"Attach tags to {spec.name} and take them off. Manage the tags themselves with octoxlabs tags.",
        no_args_is_help=True,
        rich_markup_mode="rich",
    )
    record_ids_argument = Annotated[list[str], typer.Argument(metavar=spec.record_id, help=spec.record_id_help)]

    @app.command(
        "add",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} tags add {spec.example_id} --tag prod
  octoxlabs {spec.name} tags add {spec.example_id} web-02 --tag prod --description "Production" --expires 2027-01-31

A tag the inventory does not have yet is created; --description and --expires apply only then. {BACKGROUND}
""",
    )
    def add(
        ctx: typer.Context,
        record_ids: record_ids_argument,
        tag: TagNameOption,
        description: DescriptionOption = None,
        expires: ExpiresOption = None,
        output: OutputOption = None,
    ) -> None:
        """Attach a tag to records."""
        out = Output.choose(output)
        expires_at = parse_expiry(expires)
        result = get_state(ctx).client.tags.attach(
            tag, record_ids, inventory=spec.inventory, description=description, expires_at=expires_at
        )
        kept = (description is not None and result.description != description) or (
            expires_at is not None and result.expires_at != expires_at
        )
        if kept:
            out.warning(
                f"The tag {result.name} already existed and kept its description and expiry. "
                f"Change them with: octoxlabs tags update {result.id}"
            )
        out.object(tag_record(result), summary=f"Tagged {_records(record_ids, spec)} with {result.name}")

    @app.command(
        "remove",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} tags remove {spec.example_id} --tag prod

A record that matches a saved query with the tag keeps it. {BACKGROUND}
""",
    )
    def remove(
        ctx: typer.Context, record_ids: record_ids_argument, tag: TagNameOption, output: OutputOption = None
    ) -> None:
        """Take a tag off records it was attached to."""
        out = Output.choose(output)
        try:
            get_state(ctx).client.tags.detach(tag, record_ids, inventory=spec.inventory)
        except NotFoundError as error:
            raise CLIError(
                f"The {spec.name} inventory has no tag {tag}",
                exit_code=ExitCode.NOT_FOUND,
                hint=f"List them with: octoxlabs tags list --inventory {spec.name}",
            ) from error
        out.object(
            {"tag": tag, "inventory": spec.name, "removed_from": record_ids},
            summary=f"Took {tag} off {_records(record_ids, spec)}",
        )

    return app


def record_notes_app(spec: InventorySpec) -> typer.Typer:
    """``octoxlabs <inventory> notes``: the note of a record."""
    app = typer.Typer(
        name="notes",
        help=f"Read, write and delete the note of one of the {spec.name}. A record has one note at most.",
        no_args_is_help=True,
        rich_markup_mode="rich",
    )
    record_id_argument = Annotated[str, typer.Argument(metavar=spec.record_id, help=spec.record_id_help)]

    def the_note(client: OctoxLabs, record_id: str) -> Note:
        note = client.notes.of(record_id, inventory=spec.inventory)
        if note is None:
            raise CLIError(
                f"{record_id} has no note",
                exit_code=ExitCode.NOT_FOUND,
                hint=f"Write one with: octoxlabs {spec.name} notes set {record_id} TEXT",
            )
        return note

    @app.command("get", epilog=f"[bold]Examples[/bold]\n\n  octoxlabs {spec.name} notes get {spec.example_id}\n")
    def get(ctx: typer.Context, record_id: record_id_argument, output: OutputOption = None) -> None:
        """Show the note of a record."""
        out = Output.choose(output)
        out.object(note_record(the_note(get_state(ctx).client, record_id)))

    @app.command(
        "set",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} notes set {spec.example_id} "Decommission in Q1"

The text replaces the note the record has. {BACKGROUND}
""",
    )
    def set_note(
        ctx: typer.Context,
        record_id: record_id_argument,
        text: Annotated[str, typer.Argument(metavar="TEXT", help="The note.")],
        output: OutputOption = None,
    ) -> None:
        """Write the note of a record."""
        out = Output.choose(output)
        if not text.strip():
            raise typer.BadParameter(
                f"a note needs text; delete one with: octoxlabs {spec.name} notes delete {record_id}",
                param_hint="TEXT",
            )
        note = get_state(ctx).client.notes.set(record_id, text, inventory=spec.inventory)
        out.object(note_record(note), summary=f"Wrote the note of {record_id}")

    @app.command("delete", epilog=f"[bold]Examples[/bold]\n\n  octoxlabs {spec.name} notes delete {spec.example_id}\n")
    def delete(
        ctx: typer.Context, record_id: record_id_argument, yes: YesOption = False, output: OutputOption = None
    ) -> None:
        """Delete the note of a record."""
        out = Output.choose(output)
        client = get_state(ctx).client
        note = the_note(client, record_id)
        confirm(f"Delete the note of {record_id}: {note.text!r}?", yes=yes, action="Deleting a note")
        client.notes.delete(note.id)
        out.object({**note_record(note), "deleted": True}, summary=f"Deleted the note of {record_id}")

    return app


def record_owner_app(spec: InventorySpec) -> typer.Typer:
    """``octoxlabs <inventory> owner``: the owner and team of records, picked by hand."""
    app = typer.Typer(
        name="owner",
        help=f"The owner and team of {spec.name}: show them, pick them by hand, or take back what was picked.",
        no_args_is_help=True,
        rich_markup_mode="rich",
    )
    record_id_argument = Annotated[str, typer.Argument(metavar=spec.record_id, help=spec.record_id_help)]

    @app.command("get", epilog=f"[bold]Examples[/bold]\n\n  octoxlabs {spec.name} owner get {spec.example_id}\n")
    def get(ctx: typer.Context, record_id: record_id_argument, output: OutputOption = None) -> None:
        """Show a record's owner and team, and whether they were picked by hand."""
        out = Output.choose(output)
        client = get_state(ctx).client
        record = client.inventory[spec.inventory].get(record_id, fields=["Owner", "OwnerGroup"])
        assignment = client.owner_assignments.of(record_id, inventory=spec.inventory)
        out.object(
            {
                "record": record_id,
                "inventory": spec.name,
                "owner": record.get("Owner") or None,
                "team": record.get("OwnerGroup") or None,
                "picked_by_hand": assignment is not None,
                "picked_owner": owners.owner_summary(assignment.owner) if assignment else None,
                "picked_team": owners.owner_summary(assignment.team) if assignment else None,
            }
        )

    @app.command(
        "set",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} owner set {spec.example_id} --user ada --team SOC
  octoxlabs {spec.name} owner set {spec.example_id} --team none     # keep the owner, take the team off

Up to 1,000 records at once. For one record, what is not given stays as it was picked; for several, it is taken
off. What is picked by hand beats the source fields and the rules, and is written to the
last discovery at once. The user and the team need an email address: records get it.
""",
    )
    def set_owner(
        ctx: typer.Context,
        record_ids: Annotated[list[str], typer.Argument(metavar=f"{spec.record_id}...", help=spec.record_id_help)],
        user: owners.UserOption = None,
        team: owners.TeamOption = None,
        output: OutputOption = None,
    ) -> None:
        """Pick the owner and team of records by hand."""
        out = Output.choose(output)
        if user is None and team is None:
            raise typer.BadParameter("give --user, --team or both", param_hint="--user")
        client = get_state(ctx).client
        owner_id, team_id = owners.owner_ids(client, user, team)
        ids = list(dict.fromkeys(record_ids))
        if len(ids) == 1 and (owner_id is UNSET or team_id is UNSET):
            current = client.owner_assignments.of(ids[0], inventory=spec.inventory)
            if current is not None:
                kept = (current.owner.id if current.owner else None, current.team.id if current.team else None)
                owner_id = kept[0] if owner_id is UNSET else owner_id
                team_id = kept[1] if team_id is UNSET else team_id
        owners.need_an_owner(owner_id, team_id)
        made = client.owner_assignments.assign(
            ids, inventory=spec.inventory, owner_id=owners.given(owner_id), team_id=owners.given(team_id)
        )
        out.rows(
            (
                {
                    "record": item.asset_id,
                    "owner": item.owner.email if item.owner else None,
                    "team": item.team.email if item.team else None,
                }
                for item in made
            ),
            OWNER_COLUMNS,
        )
        out.message(f"Picked the owner of {len(made)} {spec.name if len(made) != 1 else 'record'}")

    @app.command(
        "remove",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} owner remove {spec.example_id}

The record has no owner until the next discovery, or octoxlabs settings owners apply, fills it from the source
fields and the rules.
""",
    )
    def remove(
        ctx: typer.Context, record_id: record_id_argument, yes: YesOption = False, output: OutputOption = None
    ) -> None:
        """Take back the owner and team picked by hand for a record."""
        out = Output.choose(output)
        client = get_state(ctx).client
        assignment = client.owner_assignments.of(record_id, inventory=spec.inventory)
        if assignment is None:
            raise CLIError(
                f"The owner of {record_id} was not picked by hand",
                exit_code=ExitCode.NOT_FOUND,
                hint="Its owner comes from the source fields or the rules: octoxlabs settings owners --help",
            )
        confirm(f"Take back the owner picked for {record_id}?", yes=yes, action="Removing an owner")
        client.owner_assignments.delete(assignment.id)
        out.object({"record": record_id, "removed": True}, summary=f"Took back the owner picked for {record_id}")

    return app


tags_app = typer.Typer(
    name="tags",
    help="Tags: list them, and rename, change or delete them. Attach them to records with an inventory's tags add.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
TagIdArgument = Annotated[int, typer.Argument(metavar="ID", help="The tag's id.")]


@tags_app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs tags list
  octoxlabs tags list --inventory devices --search prod
""",
)
def list_tags(
    ctx: typer.Context,
    inventory: Annotated[
        str | None,
        typer.Option(
            "--inventory", "-i", metavar="INVENTORY", show_default=False, help="Only the tags of this inventory."
        ),
    ] = None,
    search: Annotated[
        str | None,
        typer.Option(
            "--search",
            "-s",
            show_default=False,
            help="Only tags whose name, or the id of a record they were attached to, holds this.",
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List tags, the newest first."""
    out = Output.choose(output)
    kind = inventories.parse(inventory)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client

    listing = Listing(lambda page, size: client.tags.list(inventory=kind, search=search, page=page, size=size), window)
    shown = out.rows((tag_record(tag) for tag in listing), TAG_COLUMNS)
    mention_more(out, listing.total, shown, "tags", window)


@tags_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs tags get 7\n")
def get_tag(ctx: typer.Context, tag_id: TagIdArgument, output: OutputOption = None) -> None:
    """Show a tag, with the records it was attached to."""
    out = Output.choose(output)
    out.object(tag_record(get_state(ctx).client.tags.get(tag_id)))


@tags_app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs tags create prod --description "Production servers"
  octoxlabs tags create admins --inventory users --expires 2027-01-31
""",
)
def create_tag(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(metavar="NAME", help="Letters, digits and _.")],
    inventory: Annotated[
        str,
        typer.Option("--inventory", "-i", metavar="INVENTORY", help="The inventory whose records the tag is for."),
    ] = "devices",
    description: DescriptionOption = None,
    expires: ExpiresOption = None,
    output: OutputOption = None,
) -> None:
    """Create a tag without attaching it to records. An inventory's tags add creates tags too."""
    out = Output.choose(output)
    kind = inventories.parse(inventory) or inventories.NAMES["devices"]
    tag = get_state(ctx).client.tags.attach(
        name, [], inventory=kind, description=description, expires_at=parse_expiry(expires)
    )
    out.object(tag_record(tag), summary=f"Created the tag {tag.name} as {tag.id}")


@tags_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs tags update 7 --name production
  octoxlabs tags update 7 --description "Production servers" --expires 2027-06-30
""",
)
def update_tag(
    ctx: typer.Context,
    tag_id: TagIdArgument,
    name: Annotated[str | None, typer.Option("--name", "-n", show_default=False, help="A new name.")] = None,
    description: DescriptionOption = None,
    expires: ExpiresOption = None,
    output: OutputOption = None,
) -> None:
    """Rename a tag, or change its description or expiry. Only the options given change."""
    out = Output.choose(output)
    if name is None and description is None and expires is None:
        raise typer.BadParameter("give at least one of --name, --description or --expires")
    tag = get_state(ctx).client.tags.update(
        tag_id, name=name, description=description, expires_at=parse_expiry(expires)
    )
    out.object(tag_record(tag), summary=f"Updated the tag {tag.name}")


@tags_app.command(
    "delete", epilog="[bold]Examples[/bold]\n\n  octoxlabs tags delete 7\n  octoxlabs tags delete 7 --yes\n"
)
def delete_tag(ctx: typer.Context, tag_id: TagIdArgument, yes: YesOption = False, output: OutputOption = None) -> None:
    """Delete a tag and take it off every record."""
    out = Output.choose(output)
    client = get_state(ctx).client
    tag = client.tags.get(tag_id)
    inventory = inventories.name_of(tag.inventory) or "records"
    confirm(
        f"Delete the tag {tag.name} and take it off {tag.asset_count} {inventory}?", yes=yes, action="Deleting a tag"
    )
    client.tags.delete(tag.id)
    out.object({"id": tag.id, "name": tag.name, "deleted": True}, summary=f"Deleted the tag {tag.name}")
