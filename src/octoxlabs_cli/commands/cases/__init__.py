"""``octoxlabs cases``: cases, their items and comments, labels, rules and teams."""

from octoxlabs_cli.commands.cases import rules
from octoxlabs_cli.commands.cases.cases import app
from octoxlabs_cli.commands.cases.items import comments_app, items_app
from octoxlabs_cli.commands.cases.labels import labels_app, teams_app

app.add_typer(items_app)
app.add_typer(comments_app)
app.add_typer(labels_app)
app.add_typer(teams_app)
app.add_typer(rules.app)

__all__ = ["app"]
