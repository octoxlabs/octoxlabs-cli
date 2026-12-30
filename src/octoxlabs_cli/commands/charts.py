"""``octoxlabs dashboards charts`` and ``widgets``: put charts and widgets on dashboards, change and delete them."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from enum import StrEnum
from itertools import cycle
from pathlib import Path
from typing import Annotated, Any

import typer
from octoxlabs import OctoxLabs
from octoxlabs.models import ChartRow, WidgetOption

from octoxlabs_cli import inventories
from octoxlabs_cli.commands._options import OutputOption, split_commas
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

charts_app = typer.Typer(
    name="charts",
    help="Charts of dashboards: counts of saved queries, or the values of a field.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
widgets_app = typer.Typer(
    name="widgets",
    help="Widgets of dashboards, such as trends and text. Each type takes options of its own.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

PALETTE = ("#3398DB", "#2ECC70", "#F39C19", "#E84B3C", "#A463BF", "#1FBC9C", "#F2C511", "#3D556E")
"""The colours of rows given without one, from the web interface's own."""


class ChartType(StrEnum):
    PIE = "pie"
    BAR = "bar"
    BAR_HORIZONTAL = "bar_horizontal"
    LINE = "line"
    DOUGHNUT = "doughnut"
    SEMI_DOUGHNUT = "semi_doughnut"
    POLAR_AREA = "polar_area"
    NUMBER = "number"
    PERCENTILE = "percentile"


class LabelPosition(StrEnum):
    INSIDE = "inside"
    OUTSIDE = "outside"


class LegendPosition(StrEnum):
    TOP = "top"
    RIGHT = "right"
    BOTTOM = "bottom"
    LEFT = "left"


DashboardArgument = Annotated[
    int, typer.Argument(metavar="DASHBOARD", help="The dashboard's id, from: octoxlabs dashboards list.")
]
ChartArgument = Annotated[
    int, typer.Argument(metavar="ID", help="The chart's id, from: octoxlabs dashboards data DASHBOARD -o table.")
]
WidgetArgument = Annotated[
    int, typer.Argument(metavar="ID", help="The widget's id, from: octoxlabs dashboards data DASHBOARD -o table.")
]
GroupByOption = Annotated[
    str | None,
    typer.Option("--group-by", metavar="FIELD", show_default=False, help="Show the values of this field."),
]
QueryIdOption = Annotated[
    str | None,
    typer.Option(
        "--query-id", "-q", metavar="ID", show_default=False, help="With --group-by: only this saved query's records."
    ),
]
InventoryOption = Annotated[
    str | None,
    typer.Option(
        "--inventory",
        "-i",
        metavar="INVENTORY",
        show_default=False,
        help="With --group-by: the inventory; the saved query's, or devices, by default.",
    ),
]
ColorOption = Annotated[
    list[str] | None,
    typer.Option(
        "--color",
        metavar="COLOR",
        show_default=False,
        help="A CSS color, such as '#3398DB', for each row or value in turn; repeat it.",
    ),
]
DescriptionOption = Annotated[str | None, typer.Option(show_default=False, help="The chart's description.")]
WidthOption = Annotated[
    int | None, typer.Option(min=1, max=12, show_default=False, help="Columns of the dashboard's 12.")
]
HeightOption = Annotated[
    int | None, typer.Option(min=1, max=100, show_default=False, help="Rows of the dashboard's grid.")
]
LabelPositionOption = Annotated[
    LabelPosition | None, typer.Option(case_sensitive=False, show_default=False, help="Where the labels go.")
]
LegendPositionOption = Annotated[
    LegendPosition | None, typer.Option(case_sensitive=False, show_default=False, help="Where the legend goes.")
]


@contextmanager
def _usage_errors() -> Iterator[None]:
    """Turn what the SDK refuses to send into a usage error."""
    try:
        yield
    except ValueError as error:
        raise typer.BadParameter(str(error)) from None


# -- Charts -----------------------------------------------------------------------------------------------------------


def _write_chart(out: Output, chart: Mapping[str, Any]) -> None:
    """A chart as the server returns it; the table leaves out how it is drawn."""
    if out.format is not OutputFormat.TABLE:
        out.object(chart)
        return
    field = chart.get("group_by_field")
    shown: dict[str, Any] = {
        "id": chart.get("id"),
        "dashboard": f"{chart.get('dashboard')} ({chart.get('dashboard_name')})",
        "name": chart.get("name"),
        "type": chart.get("chart_type"),
        "total": chart.get("total_count"),
    }
    if field:
        shown["group_by"] = field
        shown["query"] = chart.get("group_by_query_name")
        values = chart.get("group_by_data") or []
        shown["values"] = [f"{item.get('key')}: {item.get('doc_count')}" for item in values]
    else:
        shown["rows"] = [f"{row.get('id')} {row.get('label')}: {row.get('count')}" for row in chart.get("rows") or []]
    out.object(shown)


def _new_rows(client: OctoxLabs, values: list[str], colors: list[str] | None, option: str) -> list[ChartRow]:
    """The rows given as ``QUERY_ID=LABEL``; without a label, the saved query's name is one."""
    palette = cycle(colors or PALETTE)
    rows = []
    for value in values:
        query_id, _, label = value.partition("=")
        query_id, label = query_id.strip(), label.strip()
        if not query_id:
            raise typer.BadParameter(f"{value!r} is not QUERY_ID or QUERY_ID=LABEL", param_hint=option)
        rows.append(ChartRow(query_id=query_id, label=label or client.queries.get(query_id).name, color=next(palette)))
    return rows


@charts_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs dashboards charts get 12\n")
def get_chart(ctx: typer.Context, chart_id: ChartArgument, output: OutputOption = None) -> None:
    """Show a chart, with its data of the most recent discovery."""
    _write_chart(Output.choose(output), get_state(ctx).client.charts.get(chart_id))


@charts_app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards charts create 2 -n "Coverage" --type bar --row 68d3dcf0-d6fd=EDR --row a81be2c4-11aa=Antivirus
  octoxlabs dashboards charts create 2 -n "Coverage" --type pie --row 68d3dcf0-d6fd --color '#2ECC70'
  octoxlabs dashboards charts create 2 -n "By OS" --type doughnut --group-by OS.Type
  octoxlabs dashboards charts create 2 -n "Cloud by OS" --type bar --group-by OS.Type -q 68d3dcf0-d6fd --width 6

A chart shows either rows, each the count of a saved query, or the values of a field. Find saved queries with:
octoxlabs queries list. A field with more than 100 values cannot be shown. The server finds a free place for the
chart on the dashboard.
""",
)
def create_chart(
    ctx: typer.Context,
    dashboard_id: DashboardArgument,
    name: Annotated[str, typer.Option("--name", "-n", show_default=False, help="The chart's name.")],
    chart_type: Annotated[
        ChartType, typer.Option("--type", case_sensitive=False, show_default=False, help="How it is drawn.")
    ],
    row: Annotated[
        list[str] | None,
        typer.Option(
            "--row",
            metavar="QUERY_ID[=LABEL]",
            show_default=False,
            help="A row: a saved query, and its label, the query's name by default. Repeat it for more.",
        ),
    ] = None,
    group_by: GroupByOption = None,
    query_id: QueryIdOption = None,
    inventory: InventoryOption = None,
    color: ColorOption = None,
    description: DescriptionOption = None,
    width: WidthOption = None,
    height: HeightOption = None,
    label_position: LabelPositionOption = None,
    legend_position: LegendPositionOption = None,
    output: OutputOption = None,
) -> None:
    """Add a chart to a dashboard."""
    out = Output.choose(output)
    if bool(row) == bool(group_by):
        raise typer.BadParameter("give either --row or --group-by", param_hint="--row")
    if row and (query_id or inventory):
        raise typer.BadParameter("--query-id and --inventory go with --group-by", param_hint="--row")
    kind = inventories.parse(inventory)
    client = get_state(ctx).client
    rows = _new_rows(client, row, color, "--row") if row else None
    with _usage_errors():
        chart = client.charts.create(
            dashboard_id,
            name=name,
            chart_type=chart_type.value,
            rows=rows,
            group_by_field=group_by,
            group_by_query_id=query_id,
            group_by_inventory=kind,
            colors=color if group_by else None,
            description=description,
            width=width,
            height=height,
            label_position=label_position,
            legend_position=legend_position,
        )
    _write_chart(out, chart)


@charts_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards charts update 12 --name "Agent coverage" --width 6
  octoxlabs dashboards charts update 12 --add-row a81be2c4-11aa=Antivirus
  octoxlabs dashboards charts update 12 --remove-row 31       # a row's id, from: octoxlabs dashboards charts get 12
  octoxlabs dashboards charts update 12 --row 68d3dcf0-d6fd=EDR   # this row alone
  octoxlabs dashboards charts update 14 --group-by OS.Name --no-query

Only what is given changes. --row replaces all rows; --add-row and --remove-row keep the others. Charts on an
inventory's page cannot be changed.
""",
)
def update_chart(
    ctx: typer.Context,
    chart_id: ChartArgument,
    name: Annotated[str | None, typer.Option("--name", "-n", show_default=False, help="A new name.")] = None,
    chart_type: Annotated[
        ChartType | None, typer.Option("--type", case_sensitive=False, show_default=False, help="How it is drawn.")
    ] = None,
    row: Annotated[
        list[str] | None,
        typer.Option(
            "--row",
            metavar="QUERY_ID[=LABEL]",
            show_default=False,
            help="A row in place of the ones there are; repeat it.",
        ),
    ] = None,
    add_row: Annotated[
        list[str] | None,
        typer.Option("--add-row", metavar="QUERY_ID[=LABEL]", show_default=False, help="One more row; repeat it."),
    ] = None,
    remove_row: Annotated[
        list[int] | None,
        typer.Option("--remove-row", metavar="ROW_ID", show_default=False, help="A row to remove; repeat it."),
    ] = None,
    group_by: GroupByOption = None,
    query_id: QueryIdOption = None,
    no_query: Annotated[
        bool, typer.Option("--no-query", help="With a field: every record of the inventory again.")
    ] = False,
    inventory: InventoryOption = None,
    color: ColorOption = None,
    description: DescriptionOption = None,
    width: WidthOption = None,
    height: HeightOption = None,
    label_position: LabelPositionOption = None,
    legend_position: LegendPositionOption = None,
    output: OutputOption = None,
) -> None:
    """Change a chart."""
    out = Output.choose(output)
    if row and (add_row or remove_row):
        raise typer.BadParameter("--row replaces every row; leave out --add-row and --remove-row", param_hint="--row")
    if query_id and no_query:
        raise typer.BadParameter("give --query-id or --no-query, not both", param_hint="--no-query")
    changes: dict[str, Any] = {
        "name": name,
        "chart_type": chart_type,
        "group_by_field": group_by,
        "group_by_inventory": inventories.parse(inventory),
        "description": description,
        "width": width,
        "height": height,
        "label_position": label_position,
        "legend_position": legend_position,
    }
    changes = {key: value for key, value in changes.items() if value is not None}
    if not changes and not (row or add_row or remove_row or query_id or no_query or color):
        raise typer.BadParameter("give at least one thing to change, such as --name")
    client = get_state(ctx).client
    with _usage_errors():
        if row:
            changes["rows"] = _new_rows(client, row, color, "--row")
        elif add_row or remove_row:
            changes["rows"] = _edited_rows(client, chart_id, add_row or [], remove_row or [], color)
        elif color:
            changes["colors"] = color
        if query_id or no_query:
            changes["group_by_query_id"] = query_id if query_id else None
        chart = client.charts.update(chart_id, **changes)
    _write_chart(out, chart)


def _edited_rows(
    client: OctoxLabs, chart_id: int, added: list[str], removed: list[int], colors: list[str] | None
) -> list[ChartRow]:
    chart = client.charts.get(chart_id)
    if chart.get("group_by_field"):
        raise ValueError(f"chart {chart_id} shows the field {chart['group_by_field']}; give it rows with --row")
    rows = [ChartRow.from_api(row) for row in chart["rows"]]
    missing = [row_id for row_id in removed if row_id not in {row.id for row in rows}]
    if missing:
        raise ValueError(f"chart {chart_id} has no row {', '.join(map(str, missing))}")
    kept = [row for row in rows if row.id not in removed]
    free = [color for color in PALETTE if color not in {row.color for row in kept}]
    return kept + _new_rows(client, added, colors or free, "--add-row")


@charts_app.command(
    "delete",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs dashboards charts delete 12\n"
    "  octoxlabs dashboards charts delete 12 13 --yes\n\nThe web interface's recycle bin keeps them for a while.\n",
)
def delete_charts(
    ctx: typer.Context,
    chart_ids: Annotated[list[int], typer.Argument(metavar="ID...", help="The charts' ids.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete charts."""
    charts = get_state(ctx).client.charts
    found = [charts.get(chart_id) for chart_id in dict.fromkeys(chart_ids)]
    _delete(Output.choose(output), "chart", {chart["id"]: chart.get("name") for chart in found}, charts.delete, yes)


def _delete(out: Output, kind: str, names: dict[int, str | None], delete: Any, yes: bool) -> None:
    described = "; ".join(f"{item_id} ({name})" if name else str(item_id) for item_id, name in names.items())
    plural = "s" if len(names) > 1 else ""
    confirm(f"Delete the {kind}{plural} {described}?", yes=yes, action=f"Deleting {kind}s")
    for item_id in names:
        delete(item_id)
    out.object({"deleted": list(names)}, summary=f"Deleted {', '.join(map(str, names))}")


# -- Widgets ----------------------------------------------------------------------------------------------------------

WIDGET_OPTION_COLUMNS = (
    Column("name", "Name"),
    Column("type", "Type"),
    Column("required", "Required"),
    Column("default", "Default"),
    Column("choices", "Choices"),
    Column("help", "Help"),
)
OptionOption = Annotated[
    list[str] | None,
    typer.Option(
        "--option",
        metavar="NAME=VALUE",
        show_default=False,
        help="An option of the widget; repeat it. A list is JSON, or values separated by commas.",
    ),
]
OptionsFileOption = Annotated[
    str | None,
    typer.Option(
        "--options-file",
        metavar="FILE",
        show_default=False,
        help="All options as a JSON object in this file; - reads standard input. --option goes over it.",
    ),
]


def _write_widget(out: Output, widget: Mapping[str, Any]) -> None:
    """A widget as the server returns it; the table leaves out its data."""
    if out.format is not OutputFormat.TABLE:
        out.object(widget)
        return
    out.object(
        {
            "id": widget.get("id"),
            "dashboard": f"{widget.get('dashboard')} ({widget.get('dashboard_name')})",
            "title": widget.get("title"),
            "type": widget.get("slug"),
            "options": json.dumps(widget.get("options") or {}, ensure_ascii=False),
        }
    )


def _read_options(name: str | None) -> dict[str, Any] | None:
    if name is None:
        return None
    text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
    try:
        options = json.loads(text)
    except ValueError as error:
        raise typer.BadParameter(f"the file is not JSON: {error}", param_hint="--options-file") from None
    if not isinstance(options, dict):
        raise typer.BadParameter("the file does not hold a JSON object", param_hint="--options-file")
    return options


def _parse_options(client: OctoxLabs, slug: str, values: list[str] | None) -> dict[str, Any]:
    """The options given as ``NAME=VALUE``, each read as the type the widget takes."""
    if not values:
        return {}
    known = {option.name: option for option in client.widgets.options(slug)}
    parsed = {}
    for item in values:
        name, separator, value = item.partition("=")
        if not separator or not name:
            raise typer.BadParameter(f"{item!r} is not NAME=VALUE", param_hint="--option")
        if name not in known:
            choices = f"it takes {', '.join(known)}" if known else "it takes none"
            raise typer.BadParameter(f"{slug} has no option {name}; {choices}", param_hint="--option")
        parsed[name] = _option_value(known[name], value)
    return parsed


def _option_value(option: WidgetOption, value: str) -> Any:
    if option.type not in ("int", "float", "bool", "list"):
        return value  # a query's id or a text can look like a number
    try:
        return json.loads(value)
    except ValueError:
        return split_commas([value]) if option.type == "list" else value


@widgets_app.command(
    "options",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs dashboards widgets options query-trend\n",
)
def widget_options(
    ctx: typer.Context,
    slug: Annotated[str, typer.Argument(metavar="TYPE", help="The type of widget, such as query-trend.")],
    output: OutputOption = None,
) -> None:
    """List the options a type of widget takes."""
    options = get_state(ctx).client.widgets.options(slug)
    rows = (
        {
            "name": option.name,
            "label": option.label,
            "type": option.type,
            "required": option.required,
            "default": option.default,
            "choices": option.choices,
            "help": option.help_text,
        }
        for option in options
    )
    Output.choose(output).rows(rows, WIDGET_OPTION_COLUMNS)


@widgets_app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs dashboards widgets get 7\n")
def get_widget(ctx: typer.Context, widget_id: WidgetArgument, output: OutputOption = None) -> None:
    """Show a widget, with its options and data."""
    _write_widget(Output.choose(output), get_state(ctx).client.widgets.get(widget_id))


@widgets_app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards widgets options query-trend         # what the type takes
  octoxlabs dashboards widgets create 2 query-trend --title "EDR coverage" --option benchmark_query=68d3dcf0-d6fd \\
      --option target=90 --option query_type=1
  octoxlabs dashboards widgets create 2 total-asset --option asset_type=device --width 4
  octoxlabs dashboards widgets create 2 venn-diagram --options-file venn.json

Types: adapter-count-metrics, connection-statuses, consolidated-group-by, discovery, expiry-status, group-by,
group-by-field-metrics, lowest-security-score-devices, overall-octoxlabs-security-score, query-base-historical,
query-group-comparison, query-trend, security-score-historical, start-discovery, text, time-differential,
top-ten-prevalent-vulnerabilities, top-ten-vulnerabilities, total-asset, trend, venn-diagram,
vulnerability-breakdown. Newer servers may have more.
""",
)
def create_widget(
    ctx: typer.Context,
    dashboard_id: DashboardArgument,
    slug: Annotated[str, typer.Argument(metavar="TYPE", help="The type of widget; see below.")],
    title: Annotated[str | None, typer.Option("--title", "-t", show_default=False, help="The widget's title.")] = None,
    option: OptionOption = None,
    options_file: OptionsFileOption = None,
    width: Annotated[int, typer.Option(min=1, max=12, help="Columns of the dashboard's 12.")] = 3,
    height: Annotated[int, typer.Option(min=1, max=100, help="Rows of the dashboard's grid.")] = 12,
    output: OutputOption = None,
) -> None:
    """Add a widget to a dashboard."""
    out = Output.choose(output)
    options = _read_options(options_file) or {}
    client = get_state(ctx).client
    options.update(_parse_options(client, slug, option))
    _write_widget(
        out, client.widgets.create(dashboard_id, slug, title=title, options=options, width=width, height=height)
    )


@widgets_app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards widgets update 7 --title "EDR coverage" --width 6
  octoxlabs dashboards widgets update 7 --option target=95
  octoxlabs dashboards widgets update 7 --options-file venn.json

Only what is given changes: --option changes one option and keeps the others. --options-file replaces them all.
""",
)
def update_widget(
    ctx: typer.Context,
    widget_id: WidgetArgument,
    title: Annotated[str | None, typer.Option("--title", "-t", show_default=False, help="A new title.")] = None,
    option: OptionOption = None,
    options_file: OptionsFileOption = None,
    width: WidthOption = None,
    height: HeightOption = None,
    output: OutputOption = None,
) -> None:
    """Change a widget."""
    out = Output.choose(output)
    if all(value is None for value in (title, options_file, width, height)) and not option:
        raise typer.BadParameter("give at least one thing to change, such as --title")
    options = _read_options(options_file)
    client = get_state(ctx).client
    if option:
        widget = client.widgets.get(widget_id)
        current = options if options is not None else dict(widget.get("options") or {})
        options = {**current, **_parse_options(client, widget["slug"], option)}
    _write_widget(out, client.widgets.update(widget_id, title=title, options=options, width=width, height=height))


@widgets_app.command(
    "delete",
    epilog="[bold]Examples[/bold]\n\n  octoxlabs dashboards widgets delete 7\n"
    "  octoxlabs dashboards widgets delete 7 8 --yes\n\nThe web interface's recycle bin keeps them for a while.\n",
)
def delete_widgets(
    ctx: typer.Context,
    widget_ids: Annotated[list[int], typer.Argument(metavar="ID...", help="The widgets' ids.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete widgets."""
    widgets = get_state(ctx).client.widgets
    found = [widgets.get(widget_id) for widget_id in dict.fromkeys(widget_ids)]
    names = {widget["id"]: widget.get("title") or widget.get("slug") for widget in found}
    _delete(Output.choose(output), "widget", names, widgets.delete, yes)
