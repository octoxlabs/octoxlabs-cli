"""Commands only the device inventory has: ``octoxlabs devices relations`` and ``merge-recommendations``.

A relation merges devices that are one machine but reach the inventory under several hostnames. Discoveries suggest
such devices as merge recommendations, and merging one creates a relation. Relations take effect at the next
discovery.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Annotated, Any

import typer
from octoxlabs import BadRequestError
from octoxlabs.models import DeviceRelation, MergeRecommendation

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

NEXT_DISCOVERY = "Relations take effect at the next discovery."

RELATION_COLUMNS = (
    Column("id", "ID"),
    Column("primary", "Primary"),
    Column("hostnames", "Hostnames"),
    Column("note", "Note"),
)
RECOMMENDATION_COLUMNS = (
    Column("id", "ID"),
    Column("key_types", "Shared"),
    Column("keys", "Value"),
    Column("hostnames", "Hostnames"),
)


def relation_record(relation: DeviceRelation) -> dict[str, Any]:
    """A relation as the commands show it."""
    return {"id": relation.id, "primary": relation.primary, "hostnames": relation.hostnames, "note": relation.note}


def recommendation_record(recommendation: MergeRecommendation) -> dict[str, Any]:
    """A merge recommendation as the commands show it."""
    return {
        "id": recommendation.id,
        "key_types": recommendation.key_types,
        "keys": recommendation.keys,
        "hostnames": recommendation.hostnames,
    }


@contextmanager
def _explained() -> Iterator[None]:
    """Turn the server's refusals of a relation into errors that say what to do."""
    try:
        yield
    except BadRequestError as error:
        body = error.body if isinstance(error.body, dict) else {}
        if body.get("relations"):
            taken = ", ".join(map(str, body.get("hostnames") or [])) or "A hostname"
            relations = [str(relation_id) for relation_id in body["relations"]]
            raise CLIError(
                f"{taken} already belong{'s' if len(body.get('hostnames') or []) == 1 else ''} to relation "
                f"{', '.join(relations)}; a hostname can be in one relation only",
                exit_code=ExitCode.BAD_REQUEST,
                hint=f"See it with: octoxlabs devices relations get {relations[0]}",
            ) from error
        if body.get("missing_hostnames"):
            raise CLIError(
                f"No device of the last discovery has the hostname {', '.join(map(str, body['missing_hostnames']))}",
                exit_code=ExitCode.BAD_REQUEST,
                hint="Find hostnames with: octoxlabs devices search -f Hostname",
            ) from error
        raise


relations_app = typer.Typer(
    name="relations",
    help=f"Relations: devices to merge into one, as their primary hostname. {NEXT_DISCOVERY}",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
RelationIdArgument = Annotated[int, typer.Argument(metavar="ID", help="The relation's id.")]
PrimaryOption = Annotated[
    str,
    typer.Option("--primary", "-P", metavar="HOSTNAME", help="The hostname the merged device keeps."),
]
NoteOption = Annotated[str | None, typer.Option("--note", "-n", show_default=False, help="Why they are one device.")]
YesOption = Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")]


@relations_app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs devices relations list
  octoxlabs devices relations list --search web-01 --sort primary
""",
)
def list_relations(
    ctx: typer.Context,
    search: Annotated[
        str | None,
        typer.Option("--search", "-s", show_default=False, help="Only relations with a hostname that holds this."),
    ] = None,
    sort: Annotated[
        str | None,
        typer.Option(
            "--sort", metavar="FIELD", show_default=False, help="id or primary; a - in front reverses. Newest first."
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List relations."""
    out = Output.choose(output)
    if sort is not None and sort.lstrip("-") not in ("id", "primary"):
        raise typer.BadParameter(f"{sort} is not a field to sort by; use id or primary", param_hint="--sort")
    window = choose_window(limit, fetch_all, page_number)
    relations = get_state(ctx).client.device_relations
    listing = Listing(lambda page, size: relations.list(search=search, ordering=sort, page=page, size=size), window)
    shown = out.rows((relation_record(relation) for relation in listing), RELATION_COLUMNS)
    mention_more(out, listing.total, shown, "relations", window)


@relations_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs devices relations get 4\n")
def get_relation(ctx: typer.Context, relation_id: RelationIdArgument, output: OutputOption = None) -> None:
    """Show a relation."""
    out = Output.choose(output)
    out.object(relation_record(get_state(ctx).client.device_relations.get(relation_id)))


@relations_app.command(
    "create",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs devices relations create web-01 web-01.example.com --primary web-01
  octoxlabs devices relations create web-01 WEB01 --primary web-01 --note "Same server, two adapters"

Every hostname must be a device of the last discovery, and in no other relation. {NEXT_DISCOVERY}
""",
)
def create_relation(
    ctx: typer.Context,
    hostnames: Annotated[list[str], typer.Argument(metavar="HOSTNAME", help="Two or more hostnames.")],
    primary: PrimaryOption,
    note: NoteOption = None,
    output: OutputOption = None,
) -> None:
    """Merge devices into one."""
    out = Output.choose(output)
    if len(set(hostnames)) < 2:
        raise typer.BadParameter("a relation needs two or more hostnames", param_hint="HOSTNAME")
    if primary not in hostnames:
        raise typer.BadParameter(f"{primary} is not one of the hostnames", param_hint="--primary")
    with _explained():
        relation = get_state(ctx).client.device_relations.create(hostnames, primary=primary, note=note)
    out.object(relation_record(relation), summary=f"Created the relation {relation.id} of {len(hostnames)} devices")


@relations_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs devices relations update 4 --add web-01.local
  octoxlabs devices relations update 4 --remove WEB01 --primary web-01.example.com
  octoxlabs devices relations update 4 --note "Same server"
""",
)
def update_relation(
    ctx: typer.Context,
    relation_id: RelationIdArgument,
    add: Annotated[
        list[str] | None, typer.Option("--add", metavar="HOSTNAME", show_default=False, help="A hostname to add.")
    ] = None,
    remove: Annotated[
        list[str] | None,
        typer.Option("--remove", metavar="HOSTNAME", show_default=False, help="A hostname to take out."),
    ] = None,
    primary: Annotated[
        str | None,
        typer.Option("--primary", "-P", metavar="HOSTNAME", show_default=False, help="A new primary hostname."),
    ] = None,
    note: NoteOption = None,
    output: OutputOption = None,
) -> None:
    """Change a relation. Only the options given change."""
    out = Output.choose(output)
    if not (add or remove or primary is not None or note is not None):
        raise typer.BadParameter("give at least one of --add, --remove, --primary or --note")
    relations = get_state(ctx).client.device_relations
    hostnames: Sequence[str] | None = None
    if add or remove:
        current = relations.get(relation_id)
        unknown = [hostname for hostname in remove or [] if hostname not in current.hostnames]
        if unknown:
            raise typer.BadParameter(f"{', '.join(unknown)} is not in relation {relation_id}", param_hint="--remove")
        hostnames = [hostname for hostname in current.hostnames if hostname not in (remove or [])]
        hostnames += [hostname for hostname in add or [] if hostname not in hostnames]
    with _explained():
        relation = relations.update(relation_id, hostnames=hostnames, primary=primary, note=note)
    out.object(relation_record(relation), summary=f"Updated the relation {relation.id}")


@relations_app.command(
    "delete",
    epilog="""[bold]Examples[/bold]

  octoxlabs devices relations delete 4
  octoxlabs devices relations delete 4 5 6 --yes

The devices show apart again at the next discovery.
""",
)
def delete_relations(
    ctx: typer.Context,
    relation_ids: Annotated[list[int], typer.Argument(metavar="ID", help="The relations' ids.")],
    yes: YesOption = False,
    output: OutputOption = None,
) -> None:
    """Delete relations."""
    out = Output.choose(output)
    relation_ids = list(dict.fromkeys(relation_ids))
    relations = get_state(ctx).client.device_relations
    if len(relation_ids) == 1:
        relation = relations.get(relation_ids[0])
        question = f"Delete the relation {relation.id} of {', '.join(relation.hostnames)}?"
    else:
        question = f"Delete the relations {', '.join(map(str, relation_ids))}?"
    confirm(question, yes=yes, action="Deleting relations")
    if len(relation_ids) == 1:
        relations.delete(relation_ids[0])
    else:
        relations.delete_many(relation_ids)
    count = len(relation_ids)
    out.object(
        {"deleted": relation_ids},
        summary=f"Deleted {'the relation ' + str(relation_ids[0]) if count == 1 else f'{count} relations'}",
    )


recommendations_app = typer.Typer(
    name="merge-recommendations",
    help="Merge recommendations: devices that share a value, such as an IP address, and may be one device.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)


@recommendations_app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs devices merge-recommendations list
  octoxlabs devices merge-recommendations list 'type = ip'
  octoxlabs devices merge-recommendations list 'hostnames = web-01'

A query can use the fields hostnames, key (the shared value) and type (what it is, such as ip). Recommendations that
were merged are not listed.
""",
)
def list_recommendations(
    ctx: typer.Context,
    query: Annotated[str | None, typer.Argument(metavar="QUERY", show_default=False, help="A query.")] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List merge recommendations."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    recommendations = get_state(ctx).client.merge_recommendations
    listing = Listing(lambda page, size: recommendations.list(query, page=page, size=size), window)
    shown = out.rows((recommendation_record(item) for item in listing), RECOMMENDATION_COLUMNS)
    mention_more(out, listing.total, shown, "merge recommendations", window)


@recommendations_app.command(
    "merge",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs devices merge-recommendations merge LiQoVqIBfsNJ --primary web-01
  octoxlabs devices merge-recommendations merge LiQoVqIBfsNJ --primary web-01 --hostname web-01 --hostname WEB01

The merge creates a relation and takes the recommendation off the list. {NEXT_DISCOVERY}
""",
)
def merge_recommendation(
    ctx: typer.Context,
    recommendation_id: Annotated[str, typer.Argument(metavar="ID", help="The recommendation's id.")],
    primary: PrimaryOption,
    hostname: Annotated[
        list[str] | None,
        typer.Option(
            "--hostname",
            metavar="HOSTNAME",
            show_default=False,
            help="Merge only these of its hostnames; all of them by default.",
        ),
    ] = None,
    note: NoteOption = None,
    output: OutputOption = None,
) -> None:
    """Merge the devices of a recommendation into one."""
    out = Output.choose(output)
    client = get_state(ctx).client
    recommendation = client.merge_recommendations.find(recommendation_id)
    if recommendation is None:
        raise CLIError(
            f"No merge recommendation has the id {recommendation_id}",
            exit_code=ExitCode.NOT_FOUND,
            hint="It may be merged already. List them with: octoxlabs devices merge-recommendations list",
        )
    hostnames = hostname or recommendation.hostnames
    foreign = [name for name in hostnames if name not in recommendation.hostnames]
    if foreign:
        raise typer.BadParameter(
            f"{', '.join(foreign)} is not in the recommendation; it has {', '.join(recommendation.hostnames)}",
            param_hint="--hostname",
        )
    if primary not in hostnames:
        raise typer.BadParameter(f"{primary} is not one of the hostnames to merge", param_hint="--primary")
    with _explained():
        relation = client.merge_recommendations.merge(recommendation, primary=primary, hostnames=hostname, note=note)
    out.object(
        relation_record(relation), summary=f"Merged {len(hostnames)} devices as {primary} in relation {relation.id}"
    )
