"""``octoxlabs queries``: saved queries, which every inventory shares one list of."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from octoxlabs.models import Query

from octoxlabs_cli import inventories
from octoxlabs_cli.commands import owners
from octoxlabs_cli.commands._options import OutputOption, split_ids
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="queries",
    help="Saved queries: list them, save new ones, and change or delete them. Search with one through an "
    "inventory's search --query-id.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(owners.query_owner_app)

COLUMNS = (
    Column("id", "ID"),
    Column("name", "Name"),
    Column("inventory", "Inventory"),
    Column("count", "Matches"),
    Column("is_public", "Public"),
    Column("owner", "Owner"),
    Column("updated_at", "Updated"),
)


def record(query: Query) -> dict[str, Any]:
    """A saved query as the commands show it."""
    return {
        "id": query.id,
        "name": query.name,
        "inventory": inventories.name_of(query.inventory),
        "text": query.text,
        "description": query.description,
        "is_public": query.is_public,
        "is_temporary": query.is_temporary,
        "count": query.count,
        "tags": query.tag_names,
        "tag_ids": query.tag_ids,
        "owner": query.owner,
        "created_at": query.created_at,
        "updated_at": query.updated_at,
    }


InventoryOption = Annotated[
    str | None,
    typer.Option(
        "--inventory",
        "-i",
        metavar="INVENTORY",
        show_default=False,
        help="The inventory, such as devices, users or vulnerabilities.",
    ),
]
IdArgument = Annotated[str, typer.Argument(metavar="ID", help="The saved query's id.")]
NameOption = Annotated[str | None, typer.Option("--name", "-n", show_default=False, help="The query's name.")]
TextOption = Annotated[
    str | None,
    typer.Option(
        "--text",
        "-t",
        metavar="QUERY",
        show_default=False,
        help="The query, in the Octox Labs query language: see octoxlabs help query-syntax.",
    ),
]
DescriptionOption = Annotated[
    str | None, typer.Option("--description", "-d", show_default=False, help="What the query is for.")
]
TagsOption = Annotated[
    list[str] | None,
    typer.Option(
        "--tag",
        metavar="ID",
        show_default=False,
        help="The id of a tag to give the records that match. Repeat it, or separate ids with commas, for more; the "
        "tags replace the query's own.",
    ),
]


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs queries list
  octoxlabs queries list --inventory devices --search windows
  octoxlabs queries list --temporary
""",
)
def list_queries(
    ctx: typer.Context,
    inventory: InventoryOption = None,
    search: Annotated[
        str | None,
        typer.Option(
            "--search", "-s", show_default=False, help="Only queries whose name, text, description or tags hold this."
        ),
    ] = None,
    temporary: Annotated[
        bool,
        typer.Option("--temporary", help="Show the temporary queries the platform saved on its own instead."),
    ] = False,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List saved queries, the newest first: public ones and the user's own."""
    out = Output.choose(output)
    kind = inventories.parse(inventory)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client

    listing = Listing(
        lambda page, size: client.queries.list(
            search=search, inventory=kind, temporary=temporary, page=page, size=size
        ),
        window,
    )
    shown = out.rows((record(query) for query in listing), COLUMNS)
    mention_more(out, listing.total, shown, "queries", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs queries get 68d3dcf0-d6fd\n")
def get_query(ctx: typer.Context, query_id: IdArgument, output: OutputOption = None) -> None:
    """Show a saved query."""
    out = Output.choose(output)
    out.object(record(get_state(ctx).client.queries.get(query_id)))


@app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs queries create --name "Windows servers" --text "OS.Type = Windows AND Category = Server"
  octoxlabs queries create -n "Admins" -t "IsAdmin = true" --inventory users --private
""",
)
def create_query(
    ctx: typer.Context,
    name: NameOption = None,
    text: TextOption = None,
    inventory: InventoryOption = None,
    description: DescriptionOption = None,
    private: Annotated[bool, typer.Option("--private", help="Keep the query to yourself.")] = False,
    tag: TagsOption = None,
    output: OutputOption = None,
) -> None:
    """Save a query. It runs against the devices inventory unless --inventory names another."""
    out = Output.choose(output)
    if not name:
        raise typer.BadParameter("a saved query needs a name", param_hint="--name")
    if not text:
        raise typer.BadParameter("a saved query needs a query", param_hint="--text")
    kind = inventories.parse(inventory) or inventories.NAMES["devices"]
    query = get_state(ctx).client.queries.create(
        name=name,
        text=text,
        inventory=kind,
        description=description,
        is_public=not private,
        tag_ids=split_ids(tag, "--tag"),
    )
    out.object(record(query), summary=f"Saved the query {query.name} as {query.id}")


@app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs queries update 68d3dcf0-d6fd --text "OS.Type = Windows"
  octoxlabs queries update 68d3dcf0-d6fd --name "Azure machines" --private
""",
)
def update_query(
    ctx: typer.Context,
    query_id: IdArgument,
    name: NameOption = None,
    text: TextOption = None,
    description: DescriptionOption = None,
    public: Annotated[
        bool | None,
        typer.Option("--public/--private", show_default=False, help="Share the query, or keep it to yourself."),
    ] = None,
    tag: TagsOption = None,
    output: OutputOption = None,
) -> None:
    """Change a saved query. Only the options given change."""
    out = Output.choose(output)
    if name is None and text is None and description is None and public is None and tag is None:
        raise typer.BadParameter("give at least one of --name, --text, --description, --public, --private or --tag")
    query = get_state(ctx).client.queries.update(
        query_id, name=name, text=text, description=description, is_public=public, tag_ids=split_ids(tag, "--tag")
    )
    out.object(record(query), summary=f"Updated the query {query.name}")


@app.command(
    "delete",
    epilog="""[bold]Examples[/bold]

  octoxlabs queries delete 68d3dcf0-d6fd
  octoxlabs queries delete 68d3dcf0-d6fd --yes
""",
)
def delete_query(
    ctx: typer.Context,
    query_id: IdArgument,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete a saved query."""
    out = Output.choose(output)
    client = get_state(ctx).client
    query = client.queries.get(query_id)
    confirm(f"Delete the saved query {query.name} ({query.id})?", yes=yes, action="Deleting a saved query")
    client.queries.delete(query.id)
    out.object({"id": query.id, "name": query.name, "deleted": True}, summary=f"Deleted the query {query.name}")
