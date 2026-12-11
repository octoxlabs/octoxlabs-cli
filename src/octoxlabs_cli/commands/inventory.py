"""Inventory commands, such as ``octoxlabs devices``: search the asset records of a discovery.

Every inventory has the same commands; :func:`inventory_app` builds them from an
:class:`~octoxlabs_cli.inventories.InventorySpec`. Records are dynamic: their fields depend on the adapters and the
field map of the installation, so JSON output passes them on as the server sends them, and tables flatten nested
fields into dotted columns such as ``OS.Type``.
"""

# No "from __future__ import annotations": the commands are built in a function, and Typer must be able to resolve
# annotations that refer to its arguments.

import itertools
import logging
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from typing import Annotated, Any, Final

import typer
from octoxlabs import NotFoundError, OctoxLabs, OctoxLabsError
from octoxlabs.models import Inventory
from octoxlabs.resources.inventory import InventoryResource

from octoxlabs_cli import inventories
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.columns import record_columns_app
from octoxlabs_cli.commands.contexts import record_notes_app, record_owner_app, record_tags_app
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.inventories import InventorySpec
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.query_syntax import SEE_SYNTAX, no_match, query_syntax
from octoxlabs_cli.state import get_state

logger = logging.getLogger(__name__)

MAX_PAGED_RESULTS: Final = 10_000
"""Searches page through this many records at most: --page stops there, and a larger --limit reads with a scroll.

Deep pages are costly for the search engine; a scroll reads any number of records cheaply.
"""

FIELD_COLUMNS = (Column("name", "Field"), Column("type", "Type"), Column("has_keyword", "Exact match"))


def flatten(record: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    """Nested fields as dotted keys: ``{"OS": {"Type": "Linux"}}`` → ``{"OS.Type": "Linux"}``."""
    flat: dict[str, Any] = {}
    for key, value in record.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping) and value:
            flat.update(flatten(value, f"{name}."))
        else:
            flat[name] = value
    return flat


def has_field(record: Mapping[str, Any], field: str) -> bool:
    """Whether a record holds a field, which may be dotted and nested, even if its value is empty."""
    if field in record:
        return True
    head, _, rest = field.partition(".")
    value = record.get(head)
    return bool(rest) and isinstance(value, Mapping) and has_field(value, rest)


@contextmanager
def _reading(discovery: int | None) -> Iterator[None]:
    """Explain a not-found error when a discovery was chosen: not every discovery has an inventory to read."""
    try:
        yield
    except NotFoundError as error:
        if discovery is None:
            raise
        raise CLIError(
            error.message,
            exit_code=ExitCode.NOT_FOUND,
            hint=f"Only a discovery that is done and ran every connection can be read; discovery {discovery} may not "
            "be one. Find one with: octoxlabs discoveries list --status done --full",
        ) from error


def _with_saved_query(client: OctoxLabs, spec: InventorySpec, query: str, query_id: str | None) -> str:
    """The query to send: QUERY, the saved query, or both."""
    if query_id is None:
        return query
    try:
        saved = client.queries.get(query_id)
    except NotFoundError as error:
        raise CLIError(
            f"No saved query has the id {query_id}",
            exit_code=ExitCode.NOT_FOUND,
            hint=f"List them with: octoxlabs queries list --inventory {spec.name}",
        ) from error
    if saved.inventory is not spec.inventory:
        name = inventories.name_of(saved.inventory)
        searches = f"the {name} inventory" if name else "an inventory this version of the CLI does not know"
        raise CLIError(
            f"The saved query {saved.name} ({saved.id}) searches {searches}, not {spec.name}",
            exit_code=ExitCode.USAGE,
            hint=f"Search with it with: octoxlabs {name} search --query-id {saved.id}" if name else None,
        )
    if not query.strip():
        return saved.text
    return f"({saved.text}) AND ({query})" if saved.text.strip() else query


def _split(values: list[str] | None) -> list[str]:
    return [item.strip() for value in values or [] for item in value.split(",") if item.strip()]


QueryArgument = Annotated[
    str,
    typer.Argument(
        metavar="QUERY",
        show_default=False,
        help=f"A query in the Octox Labs query language, quoted as one argument: {SEE_SYNTAX} explains it. Empty "
        "matches every record.",
    ),
]
FieldsOption = Annotated[
    list[str] | None,
    typer.Option(
        "--field",
        "-f",
        metavar="FIELD",
        show_default=False,
        help="A field to show, such as OS.Type. Repeat it, or separate fields with commas. Your columns when omitted: "
        "see the columns command.",
    ),
]
SortOption = Annotated[
    list[str] | None,
    typer.Option(
        "--sort",
        metavar="FIELD",
        show_default=False,
        help="A field to sort by; prefix it with - for descending order, as in --sort=-LastSeen. Repeat it, or "
        "separate fields with commas.",
    ),
]
QueryIdOption = Annotated[
    str | None,
    typer.Option(
        "--query-id",
        "-q",
        metavar="ID",
        show_default=False,
        help="Search with this saved query of the inventory. With QUERY too, records must match both.",
    ),
]
DiscoveryOption = Annotated[
    int | None,
    typer.Option(
        "--discovery",
        metavar="ID",
        min=1,
        show_default=False,
        help="Read this discovery instead of the most recent one. It must be done and have run every connection: a "
        "discovery of selected connections updates the inventory of the full one before it.",
    ),
]


def inventory_app(spec: InventorySpec) -> typer.Typer:
    """The command group of one inventory."""
    app = typer.Typer(
        name=spec.name,
        help=f"Search the {spec.title or spec.name} inventory. Searches read the most recent completed discovery."
        + "".join(f" Also: octoxlabs {alias}." for alias in spec.aliases),
        epilog=f"The query language: {SEE_SYNTAX}\n\nThe field names: octoxlabs {spec.name} fields",
        no_args_is_help=True,
        rich_markup_mode="rich",
    )
    fields_example = ",".join(spec.example_fields)

    def resource(ctx: typer.Context) -> InventoryResource:
        return get_state(ctx).client.inventory[spec.inventory]

    @app.command(
        "search",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} search
  octoxlabs {spec.name} search '{spec.example_query}'
  octoxlabs {spec.name} search '{spec.example_query}' -f {fields_example} --limit 100
  octoxlabs {spec.name} search '{spec.example_query}' --page 3
  octoxlabs {spec.name} search --query-id 68d3dcf0-d6fd
  octoxlabs {spec.name} search --all -o jsonl > {spec.name}.jsonl

"""
        + query_syntax(spec.name),
    )
    def search(
        ctx: typer.Context,
        query: QueryArgument = "",
        query_id: QueryIdOption = None,
        field: FieldsOption = None,
        sort: SortOption = None,
        discovery: DiscoveryOption = None,
        limit: LimitOption = None,
        page_number: PageOption = None,
        fetch_all: AllOption = False,
        output: OutputOption = None,
    ) -> None:
        """Search the records that match a query."""
        out = Output.choose(output)
        window = choose_window(limit, fetch_all, page_number)
        count = window.limit
        if window.page > 1 and window.offset + (count or 0) > MAX_PAGED_RESULTS:
            raise typer.BadParameter(
                f"pages reach only the first {MAX_PAGED_RESULTS:,} records; use --all to read beyond them",
                param_hint="--page",
            )
        fields = _split(field)
        ordering = _split(sort)
        inventory = resource(ctx)
        query = _with_saved_query(get_state(ctx).client, spec, query, query_id)

        listing: Listing[dict[str, Any]] | None = None
        records: Iterable[dict[str, Any]]
        if count is not None and count <= MAX_PAGED_RESULTS:
            listing = Listing(
                lambda page, size: inventory.search(
                    query, fields=fields, ordering=ordering, page=page, size=size, discovery_id=discovery
                ),
                window,
            )
            records = listing
        else:
            scroll = inventory.scroll(query, fields=fields, ordering=ordering, discovery_id=discovery)
            records = scroll if count is None else itertools.islice(scroll, count)

        seen = _FieldWatch(fields)
        with _reading(discovery):
            shown = _write(out, seen.watch(records), fields)
            if listing is not None:
                mention_more(out, listing.total, shown, spec.name, window)
            elif count is not None and shown == count:
                mention_more(out, inventory.count(query, discovery_id=discovery), shown, spec.name, window)
        if shown == 0 and window.page == 1 and query.strip():
            out.message(_no_match(inventory, spec, query))
        for missing in seen.missing():
            out.warning(f"No record has the field {missing}. List the fields with: octoxlabs {spec.name} fields")

    @app.command(
        "count",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} count
  octoxlabs {spec.name} count '{spec.example_query}'
  octoxlabs {spec.name} count --query-id 68d3dcf0-d6fd

The query syntax: {SEE_SYNTAX}
""",
    )
    def count_records(
        ctx: typer.Context,
        query: QueryArgument = "",
        query_id: QueryIdOption = None,
        discovery: DiscoveryOption = None,
        output: OutputOption = None,
    ) -> None:
        """Count the records that match a query, without fetching them."""
        out = Output.choose(output)
        query = _with_saved_query(get_state(ctx).client, spec, query, query_id)
        with _reading(discovery):
            total = resource(ctx).count(query, discovery_id=discovery)
        out.object({"count": total}, summary=f"{total} {spec.name}")
        if total == 0 and query.strip():
            out.message(_no_match(resource(ctx), spec, query))

    @app.command(
        "get",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} get {spec.example_id}
  octoxlabs {spec.name} get {spec.example_id} -f {fields_example} -o json
""",
    )
    def get_record(
        ctx: typer.Context,
        record_id: Annotated[str, typer.Argument(metavar=spec.record_id, help=spec.record_id_help)],
        field: FieldsOption = None,
        discovery: DiscoveryOption = None,
        output: OutputOption = None,
    ) -> None:
        """Show one record, with every field unless --field picks some."""
        out = Output.choose(output)
        with _reading(discovery):
            data = resource(ctx).get(record_id, fields=_split(field) or None, discovery_id=discovery)
        out.object(flatten(data) if out.format is OutputFormat.TABLE else data)

    @app.command(
        "fields",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} fields
  octoxlabs {spec.name} fields -o json

Fields with an exact match can be compared whole, as in {spec.example_query}.
""",
    )
    def list_fields(ctx: typer.Context, output: OutputOption = None) -> None:
        """List the fields that the records of this inventory can have."""
        out = Output.choose(output)
        fields = sorted(resource(ctx).fields().values(), key=lambda info: info.name.lower())
        out.rows(
            ({"name": info.name, "type": info.value_type, "has_keyword": info.has_keyword} for info in fields),
            FIELD_COLUMNS,
        )

    app.add_typer(record_tags_app(spec))
    app.add_typer(record_notes_app(spec))
    if spec.inventory is Inventory.DEVICE:
        app.add_typer(record_owner_app(spec))
    app.add_typer(record_columns_app(spec))
    return app


def _no_match(inventory: InventoryResource, spec: InventorySpec, query: str) -> str:
    """Why a query found nothing; the inventory's fields are read for it, and left out when they cannot be."""
    try:
        known: set[str] | None = set(inventory.fields())
    except OctoxLabsError as error:
        logger.debug("Could not read the fields of %s", spec.name, exc_info=error)
        known = None
    return no_match(spec.name, query, known)


def _write(out: Output, records: Iterable[dict[str, Any]], fields: list[str]) -> int:
    """Write the records: as the server sent them in JSON, flattened into columns in a table."""
    if out.format is not OutputFormat.TABLE:
        return out.rows(records, ())
    rows = [flatten(record) for record in records]
    keys = list(dict.fromkeys(key for row in rows for key in row))
    # Requested fields come first, in their order; a nested one, such as OS, as its flattened parts.
    names: dict[str, None] = {}
    for field in fields:
        names.update((key, None) for key in keys if key == field or key.startswith(f"{field}."))
    names.update((key, None) for key in keys)
    return out.rows(rows, [Column(name) for name in names or fields])


class _FieldWatch:
    """Notes which of the requested fields came back, to warn about names that match no field."""

    def __init__(self, fields: list[str]) -> None:
        self._fields = fields
        self._found: set[str] = set()
        self._records = 0

    def watch(self, records: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
        for record in records:
            self._records += 1
            self._found.update(field for field in self._fields if has_field(record, field))
            yield record

    def missing(self) -> list[str]:
        """The requested fields that no record had; none when there were no records to tell by."""
        if not self._records:
            return []
        return [field for field in self._fields if field not in self._found]
