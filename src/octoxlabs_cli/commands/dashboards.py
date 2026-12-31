"""``octoxlabs dashboards``: dashboards, the data of their charts and widgets, and changes to them."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Annotated, Any

import typer
from octoxlabs.models import Dashboard, DashboardData

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.charts import charts_app, widgets_app
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output, OutputFormat
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

app = typer.Typer(
    name="dashboards",
    help="Dashboards: create, change and delete them and their charts and widgets, and read their data as JSON, to "
    "draw them elsewhere.",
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
NameOption = Annotated[str | None, typer.Option("--name", "-n", show_default=False, help="The dashboard's name.")]
DescriptionOption = Annotated[
    str | None, typer.Option("--description", "-d", show_default=False, help="The dashboard's description.")
]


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


@app.command(
    "create",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards create --name "EDR coverage"
  octoxlabs dashboards create -n "Cloud" -d "Cloud accounts and their owners" --public
  octoxlabs dashboards create -n "SOC" --group SOC

Then put charts on it: octoxlabs dashboards charts create --help
""",
)
def create_dashboard(
    ctx: typer.Context,
    name: NameOption = None,
    description: DescriptionOption = None,
    public: Annotated[bool, typer.Option("--public", help="Let every user see and use it.")] = False,
    groups: Annotated[
        list[str] | None,
        typer.Option(
            "--group",
            "-g",
            metavar="GROUP",
            show_default=False,
            help="Share it with this group, by name or id; repeatable. Only administrators can.",
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Create an empty dashboard. Only you and administrators see it, unless you share it."""
    out = Output.choose(output)
    if not name:
        raise typer.BadParameter("a dashboard needs a name", param_hint="--name")
    if public and groups:
        raise typer.BadParameter("every user sees a public dashboard: give either --public or --group")
    client = get_state(ctx).client
    group_ids = [lookup.group(client, value, detail=False).id for value in groups or []]
    dashboard = client.dashboards.create(
        name=name,
        description=description,
        is_public=public,
        group_ids=list(dict.fromkeys(group_ids)) or None,
    )
    out.object(record(dashboard), summary=f"Created the dashboard {dashboard.name} (id {dashboard.id})")


@app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards update 2 --name "EDR and antivirus"
  octoxlabs dashboards update 2 --private --add-group SOC
  octoxlabs dashboards update 2 --remove-group Interns
""",
)
def update_dashboard(
    ctx: typer.Context,
    dashboard_id: IdArgument,
    name: NameOption = None,
    description: DescriptionOption = None,
    public: Annotated[
        bool | None,
        typer.Option(
            "--public/--private",
            show_default=False,
            help="Let every user see it, or only its owner, its groups and administrators.",
        ),
    ] = None,
    add_group: Annotated[
        list[str] | None,
        typer.Option(
            metavar="GROUP",
            show_default=False,
            help="Share it with this group too, by name or id; repeatable. Only administrators can.",
        ),
    ] = None,
    remove_group: Annotated[
        list[str] | None,
        typer.Option(
            metavar="GROUP",
            show_default=False,
            help="Stop sharing it with this group, by name or id; repeatable. Only administrators can.",
        ),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Change a dashboard. Only the options given change."""
    out = Output.choose(output)
    if name is None and description is None and public is None and not add_group and not remove_group:
        raise typer.BadParameter(
            "give at least one of --name, --description, --public, --private, --add-group or --remove-group"
        )
    if name is not None and not name:
        raise typer.BadParameter("a dashboard needs a name", param_hint="--name")
    client = get_state(ctx).client
    group_ids: list[int] | None = None
    if add_group or remove_group:
        current = client.dashboards.get(dashboard_id)
        shared = {group.id: group.name for group in current.groups}
        for value in dict.fromkeys(remove_group or []):
            found = next((key for key, label in shared.items() if value in (label, str(key))), None)
            if found is None:
                raise typer.BadParameter(
                    f"{current.name} is not shared with the group {value}", param_hint="--remove-group"
                )
            del shared[found]
        added = [lookup.group(client, value, detail=False).id for value in add_group or []]
        group_ids = list(dict.fromkeys([*shared, *added]))
    dashboard = client.dashboards.update(
        dashboard_id, name=name, description=description, is_public=public, group_ids=group_ids
    )
    out.object(record(dashboard), summary=f"Updated the dashboard {dashboard.name}")


@app.command(
    "delete",
    epilog="""[bold]Examples[/bold]

  octoxlabs dashboards delete 2
  octoxlabs dashboards delete 2 3 --yes

The web interface's recycle bin keeps them for a while.
""",
)
def delete_dashboards(
    ctx: typer.Context,
    dashboard_ids: Annotated[
        list[int], typer.Argument(metavar="ID...", help="The dashboards' ids, from: octoxlabs dashboards list.")
    ],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete dashboards, with their charts and widgets."""
    out = Output.choose(output)
    dashboards = get_state(ctx).client.dashboards
    found = [dashboards.get(dashboard_id) for dashboard_id in dict.fromkeys(dashboard_ids)]
    plural = "s" if len(found) > 1 else ""
    described = "; ".join(_described(dashboard) for dashboard in found)
    confirm(
        f"Delete the dashboard{plural} {described}, with {'their' if plural else 'its'} charts and widgets?",
        yes=yes,
        action="Deleting dashboards",
    )
    for dashboard in found:
        dashboards.delete(dashboard.id)
    names = ", ".join(dashboard.name for dashboard in found)
    out.object({"deleted": [dashboard.id for dashboard in found]}, summary=f"Deleted the dashboard{plural} {names}")


def _described(dashboard: Dashboard) -> str:
    """A dashboard as the question before deleting it names it, with who else loses it."""
    notes = [f"id {dashboard.id}"]
    if dashboard.is_constant:
        notes.append("built in")
    if dashboard.is_public:
        notes.append("public")
    elif dashboard.groups:
        notes.append(f"shared with {', '.join(group.name for group in dashboard.groups)}")
    return f"{dashboard.name} ({', '.join(notes)})"
