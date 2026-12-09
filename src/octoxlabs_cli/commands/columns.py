"""``octoxlabs devices columns`` and the like: the fields a user shows for an inventory.

The web interface shows these columns, and a search without ``--field`` returns them. Each user has their own list
per inventory; a command changes the list of the token's user.
"""

# No "from __future__ import annotations": Typer resolves the annotations of the commands built in a function.

from typing import Annotated, Any

import typer
from octoxlabs import BadRequestError, UnsupportedError
from octoxlabs.resources.inventory import InventoryResource

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.inventories import InventorySpec
from octoxlabs_cli.output import Output
from octoxlabs_cli.prompts import confirm
from octoxlabs_cli.state import get_state

FieldsArgument = Annotated[
    list[str],
    typer.Argument(metavar="FIELD", help="A field, such as OS.Type. Several, or separated with commas."),
]


def _split(values: list[str]) -> list[str]:
    return [item.strip() for value in values for item in value.split(",") if item.strip()]


def record_columns_app(spec: InventorySpec) -> typer.Typer:
    """The ``columns`` command group of one inventory."""
    app = typer.Typer(
        name="columns",
        help="The fields you show for this inventory: the web interface's columns, and what a search without "
        "--field returns.",
        no_args_is_help=True,
        rich_markup_mode="rich",
    )
    example = " ".join(spec.example_fields)

    def resource(ctx: typer.Context) -> InventoryResource:
        return get_state(ctx).client.inventory[spec.inventory]

    def show(out: Output, columns: list[str], summary: str | None = None) -> None:
        data: dict[str, Any] = {"inventory": spec.name, "columns": columns}
        out.object(data, summary=summary)

    def save(ctx: typer.Context, columns: list[str]) -> list[str]:
        if not columns:
            raise CLIError("At least one column must stay", exit_code=ExitCode.USAGE)
        try:
            return resource(ctx).set_columns(columns)
        except BadRequestError as exc:
            raise CLIError(
                exc.message, exit_code=ExitCode.BAD_REQUEST, hint=f"List the fields with: octoxlabs {spec.name} fields"
            ) from exc

    @app.command("get", epilog=f"[bold]Examples[/bold]\n\n  octoxlabs {spec.name} columns get\n")
    def get_columns(ctx: typer.Context, output: OutputOption = None) -> None:
        """Show your columns, in order."""
        show(Output.choose(output), resource(ctx).columns())

    @app.command(
        "set",
        epilog=f"""[bold]Examples[/bold]

  octoxlabs {spec.name} columns set {example}

The columns are replaced, in the order given. List the fields with: octoxlabs {spec.name} fields
""",
    )
    def set_columns(ctx: typer.Context, fields: FieldsArgument, output: OutputOption = None) -> None:
        """Replace your columns."""
        out = Output.choose(output)
        columns = save(ctx, list(dict.fromkeys(_split(fields))))
        show(out, columns, summary=f"Columns: {', '.join(columns)}")

    @app.command(
        "add",
        epilog=f"[bold]Examples[/bold]\n\n  octoxlabs {spec.name} columns add {spec.example_fields[-1]}\n\n"
        "New columns go to the end.\n",
    )
    def add_columns(ctx: typer.Context, fields: FieldsArgument, output: OutputOption = None) -> None:
        """Add columns after yours."""
        out = Output.choose(output)
        current = resource(ctx).columns()
        added = [field for field in dict.fromkeys(_split(fields)) if field not in current]
        if not added:
            show(out, current, summary="The columns are already there")
            return
        columns = save(ctx, current + added)
        show(out, columns, summary=f"Added {', '.join(added)}")

    @app.command(
        "remove",
        epilog=f"[bold]Examples[/bold]\n\n  octoxlabs {spec.name} columns remove {spec.example_fields[-1]}\n",
    )
    def remove_columns(ctx: typer.Context, fields: FieldsArgument, output: OutputOption = None) -> None:
        """Remove columns."""
        out = Output.choose(output)
        current = resource(ctx).columns()
        removing = list(dict.fromkeys(_split(fields)))
        if absent := [field for field in removing if field not in current]:
            verb = "is" if len(absent) == 1 else "are"
            raise typer.BadParameter(
                f"{', '.join(absent)} {verb} not among the columns: {', '.join(current)}", param_hint="FIELD"
            )
        columns = save(ctx, [field for field in current if field not in removing])
        show(out, columns, summary=f"Removed {', '.join(removing)}")

    @app.command(
        "reset",
        epilog=f"[bold]Examples[/bold]\n\n  octoxlabs {spec.name} columns reset --yes\n",
    )
    def reset_columns(
        ctx: typer.Context,
        yes: Annotated[bool, typer.Option("--yes", "-y", help="Reset without asking first.")] = False,
        output: OutputOption = None,
    ) -> None:
        """Set your columns back to the default ones."""
        out = Output.choose(output)
        confirm(f"Set your {spec.name} columns back to the defaults?", yes=yes, action="Resetting the columns")
        try:
            columns = resource(ctx).reset_columns()
        except UnsupportedError as exc:
            raise CLIError(
                f"This Octox Labs version resets only the devices columns, not the {spec.name} ones",
                hint=f"Upgrade the platform, or pick the fields with: octoxlabs {spec.name} columns set FIELD...",
            ) from exc
        show(out, columns, summary=f"Columns: {', '.join(columns)}")

    return app
