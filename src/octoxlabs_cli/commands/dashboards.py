"""``octoxlabs dashboards``: dashboards, and the data of their charts and widgets."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Annotated, Any

import typer
from octoxlabs.models import Dashboard, DashboardData

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.charts import charts_app, widgets_app
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="dashboards",
    help="Dashboards: list them, read the data of their charts and widgets as JSON, to draw them elsewhere, and "
    "change their charts and widgets.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
app.add_typer(charts_app)
app.add_typer(widgets_app)

COLUMNS = (
    Column("id", "ID"),
    Column("name", "Name"),
    Column("is_public", "Public"),
    Column("is_built_in", "Built in"),
    Column("groups", "Groups"),
    Column("updated_at", "Updated"),
)

ITEM_COLUMNS = (
    Column("kind", "Kind"),
    Column("id", "ID"),
    Column("name", "Name"),
    Column("type", "Type"),
    Column("total", "Total"),
    Column("rows", "Rows"),
)

IdArgument = Annotated[int, typer.Argument(metavar="ID", help="The dashboard's id, from: octoxlabs dashboards list.")]


def record(dashboard: Dashboard) -> dict[str, Any]:
    """A dashboard as the commands show it."""
    return {
        "id": dashboard.id,
        "name": dashboard.name,
        "description": dashboard.description,
        "is_public": dashboard.is_public,
        "is_built_in": dashboard.is_constant,
        "groups": [group.name for group in dashboard.groups],
        "created_at": dashboard.created_at,
        "updated_at": dashboard.updated_at,
    }


def data_record(data: DashboardData) -> dict[str, Any]:
    """A dashboard with its charts and widgets, which are the server's JSON objects as they are."""
    return {
        "dashboard": record(data.dashboard),
        "discovery_id": data.discovery_id,
        "charts": data.charts,
        "widgets": data.widgets,
    }


def overview(data: DashboardData) -> Iterator[dict[str, Any]]:
    """One line per chart and widget, for the table view of their data."""
    for chart in data.charts:
        rows = chart.get("rows")
        yield {
            "kind": "chart",
            "id": chart.get("id"),
            "name": chart.get("name"),
            "type": chart.get("chart_type"),
            "total": chart.get("total_count"),
            "rows": ", ".join(_row(row) for row in rows if isinstance(row, Mapping))
            if isinstance(rows, list)
            else None,
        }
    for widget in data.widgets:
        yield {
            "kind": "widget",
            "id": widget.get("id"),
            "name": widget.get("title"),
            "type": widget.get("slug"),
            "total": None,
            "rows": None,
        }


def _row(row: Mapping[str, Any]) -> str:
    label = row.get("label") or row.get("query_name") or "?"
    return f"{label}: {row.get('count')}"


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards list
  octoxlabs dashboards list --search cloud
""",
)
def list_dashboards(
    ctx: typer.Context,
    search: Annotated[
        str | None,
        typer.Option(
            "--search", "-s", show_default=False, help="Only dashboards whose name or description hold this."
        ),
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List the dashboards you can see: your own, public ones, and those shared with your groups."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    client = get_state(ctx).client

    listing = Listing(lambda page, size: client.dashboards.list(search=search, page=page, size=size), window)
    shown = out.rows((record(dashboard) for dashboard in listing), COLUMNS)
    mention_more(out, listing.total, shown, "dashboards", window)


@app.command("get", epilog="[bold]Examples[/bold]\n\n  octoxlabs dashboards get 2\n")
def get_dashboard(ctx: typer.Context, dashboard_id: IdArgument, output: OutputOption = None) -> None:
    """Show a dashboard."""
    out = Output.choose(output)
    out.object(record(get_state(ctx).client.dashboards.get(dashboard_id)))


@app.command(
    "data",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards data 2
  octoxlabs dashboards data 2 --discovery 150
  octoxlabs dashboards data 2 -o table
""",
)
def dashboard_data(
    ctx: typer.Context,
    dashboard_id: IdArgument,
    discovery: Annotated[
        int | None,
        typer.Option(
            "--discovery",
            metavar="ID",
            show_default=False,
            help="The data saved when this completed discovery finished, instead of the current data. Charts and "
            "widgets added since are missing.",
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Show the data of a dashboard's charts and widgets.

    Charts and widgets are written as the server returns them: what their data holds depends on their type, such as
    the rows and counts of a chart or the widget_data of a widget. As a table, one line per chart and widget; read
    the full data as JSON.
    """
    out = Output.choose(output)
    data = get_state(ctx).client.dashboards.data(dashboard_id, discovery_id=discovery)
    if out.format is not OutputFormat.TABLE:
        out.object(data_record(data))
        return
    shown = out.rows(overview(data), ITEM_COLUMNS)
    if shown:
        out.message(f"For each chart's and widget's full data: octoxlabs dashboards data {dashboard_id} -o json")
    else:
        out.message(f"The dashboard {data.dashboard.name} has no charts or widgets")
