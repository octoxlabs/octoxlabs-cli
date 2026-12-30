"""``octoxlabs queries folders``: the folders saved queries are kept in."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs
from octoxlabs.models import JSON, Inventory, QueryFolder, QueryFolderDeletion

from octoxlabs_cli import inventories
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="folders",
    help="Folders of saved queries: list, create, rename and delete them. Each holds the queries of one inventory. "
    "Put queries in one with octoxlabs queries move.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

COLUMNS = (
    Column("path", "Path"),
    Column("id", "ID"),
    Column("inventory", "Inventory"),
    Column("folder_count", "Folders"),
    Column("query_count", "Queries"),
    Column("created_by", "Created by"),
)
NAMES_SHOWN = 20
"""How many of the queries that would go the question about deleting a folder names."""

FolderArgument = Annotated[
    str, typer.Argument(metavar="FOLDER", help="The folder's path, such as Security/EDR, or its id.")
]
InventoryOption = Annotated[
    str | None,
    typer.Option(
        "--inventory",
        "-i",
        metavar="INVENTORY",
        show_default=False,
        help="The folder's inventory, when folders of several inventories have the same path.",
    ),
]


def record(path: str, folder: QueryFolder) -> dict[str, Any]:
    """A folder as the commands show it."""
    return {
        "id": folder.id,
        "name": folder.name,
        "path": path,
        "inventory": inventories.name_of(folder.inventory),
        "parent_id": folder.parent_id,
        "folder_count": folder.folder_count,
        "query_count": folder.query_count,
        "created_by": folder.created_by,
        "created_at": folder.created_at,
    }


def resolve(client: OctoxLabs, text: str, inventory: Inventory | None = None) -> tuple[str, QueryFolder]:
    """The folder a path or an id names, with its path."""
    wanted = text.strip().strip("/")
    folders = list(client.query_folders.walk(inventory=inventory))
    found = [(path, folder) for path, folder in folders if folder.id == wanted]
    found = found or [(path, folder) for path, folder in folders if path == wanted]
    if not found:
        where = f"{inventories.name_of(inventory)} " if inventory is not None else ""
        raise CLIError(
            f"There is no {where}folder {text}",
            exit_code=ExitCode.NOT_FOUND,
            hint="List them with: octoxlabs queries folders list",
        )
    if len(found) > 1:
        ids = ", ".join(f"{folder.id} ({inventories.name_of(folder.inventory)})" for _, folder in found)
        raise CLIError(
            f"Several folders have the path {wanted}: {ids}", exit_code=ExitCode.USAGE, hint="Give the folder's id."
        )
    return found[0]


def _check_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise typer.BadParameter("a folder needs a name")
    if "/" in name:
        raise typer.BadParameter("a folder's name cannot hold /, which separates the folders of a path")
    return name


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs queries folders list
  octoxlabs queries folders list --inventory devices
  octoxlabs queries list --folder Security/EDR
""",
)
def list_folders(
    ctx: typer.Context,
    inventory: Annotated[
        str | None,
        typer.Option(
            "--inventory", "-i", metavar="INVENTORY", show_default=False, help="Only folders of this inventory."
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """List every folder with its path. The counts are of what is directly in it."""
    out = Output.choose(output)
    kind = inventories.parse(inventory)
    folders = get_state(ctx).client.query_folders.walk(inventory=kind)
    out.rows((record(path, folder) for path, folder in folders), COLUMNS)


@app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs queries folders create Security
  octoxlabs queries folders create Security/EDR
  octoxlabs queries folders create Admins --inventory users
""",
)
def create_folder(
    ctx: typer.Context,
    path: Annotated[
        str,
        typer.Argument(
            metavar="PATH", help="The new folder's name, after the path of the folder to create it in, if any."
        ),
    ],
    inventory: Annotated[
        str | None,
        typer.Option(
            "--inventory",
            "-i",
            metavar="INVENTORY",
            show_default=False,
            help="The inventory of the queries it will hold: devices by default, or that of the folder it is in.",
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Create a folder. The folder it goes in must exist."""
    out = Output.choose(output)
    kind = inventories.parse(inventory)
    parent_text, _, name = path.strip().strip("/").rpartition("/")
    name = _check_name(name)
    client = get_state(ctx).client
    parent_id = None
    if parent_text:
        parent_path, parent = resolve(client, parent_text, kind)
        parent_id, kind = parent.id, parent.inventory
        name_path = f"{parent_path}/{name}"
    else:
        name_path = name
    folder = client.query_folders.create(name, inventory=kind or Inventory.DEVICE, parent_id=parent_id)
    out.object(record(name_path, folder), summary=f"Created the folder {name_path} as {folder.id}")


@app.command(
    "rename",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs queries folders rename Security/EDR XDR\n",
)
def rename_folder(
    ctx: typer.Context,
    folder: FolderArgument,
    name: Annotated[str, typer.Argument(metavar="NAME", help="Its new name, without a path.")],
    inventory: InventoryOption = None,
    output: OutputOption = None,
) -> None:
    """Give a folder another name. What is in it stays."""
    out = Output.choose(output)
    name = _check_name(name)
    client = get_state(ctx).client
    path, current = resolve(client, folder, inventories.parse(inventory))
    renamed = client.query_folders.rename(current.id, name)
    new_path = f"{path.removesuffix(current.name)}{renamed.name}"
    # The server counts nothing in its answer to a change.
    counts = {"folder_count": current.folder_count, "query_count": current.query_count}
    out.object(
        {**record(new_path, renamed), **counts, "created_by": current.created_by},
        summary=f"Renamed the folder {path} to {new_path}",
    )


@app.command(
    "delete",
    epilog="""[bold]Examples[/bold]

  octoxlabs queries folders delete Security/EDR
  octoxlabs queries folders delete Security/EDR --yes

To keep its queries, move them out first: octoxlabs queries move ID --root
""",
)
def delete_folder(
    ctx: typer.Context,
    folder: FolderArgument,
    inventory: InventoryOption = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete a folder with every folder and saved query in it, other users' private queries included.

    Without --yes, it first shows what would go and what uses those queries.
    """
    out = Output.choose(output)
    client = get_state(ctx).client
    path, current = resolve(client, folder, inventories.parse(inventory))
    going = client.query_folders.deletion(current.id)
    if not yes:
        _show_deletion(out, going)
    holds = (
        f" with {_count(going.folders, 'folder')} and {_count(going.queries, 'saved query', 'saved queries')} in it"
    )
    confirm(f"Delete the folder {path} ({current.id}){holds}?", yes=yes, action=f"Deleting the folder {path}{holds}")
    client.query_folders.delete(current.id)
    out.object(
        {
            "id": current.id,
            "path": path,
            "deleted": True,
            "folders": going.folders,
            "queries": [{"id": query["id"], "name": query["name"]} for query in going.queries],
        },
        summary=f"Deleted the folder {path}{holds}",
    )


def _show_deletion(out: Output, going: QueryFolderDeletion) -> None:
    for label, items in (("Folders in it", going.folders), ("Saved queries in it", going.queries)):
        if items:
            out.message(f"{label}: {_names(items)}")
    for kind, items in going.affected.items():
        out.message(f"These {kind.replace('_', ' ')} use its queries: {_names(items)}")


def _names(items: Sequence[JSON]) -> str:
    names = ", ".join(str(item["name"]) for item in items[:NAMES_SHOWN])
    more = len(items) - NAMES_SHOWN
    return f"{names} and {more} more" if more > 0 else names


def _count(items: Sequence[JSON], one: str, many: str | None = None) -> str:
    return f"{len(items)} {one if len(items) == 1 else many or one + 's'}"
