"""Options shared by commands."""

import re
from datetime import date, datetime, timedelta
from typing import Annotated

import typer

from octoxlabs_cli.env import ENV_OUTPUT
from octoxlabs_cli.output import OutputFormat
from octoxlabs_cli.settings import parse_seconds

OutputOption = Annotated[
    OutputFormat | None,
    typer.Option(
        "--output",
        "-o",
        envvar=ENV_OUTPUT,
        case_sensitive=False,
        show_default=False,
        help="Output format: table, json or jsonl. Defaults to table at a terminal and JSON otherwise.",
    ),
]


def split_commas(values: list[str] | None) -> list[str] | None:
    """The values of a repeatable option, each of which may hold several separated by commas, as in -c 12,15."""
    if values is None:
        return None
    return [item.strip() for value in values for item in value.split(",") if item.strip()]


def split_ids(values: list[str] | None, option: str) -> list[int] | None:
    """The ids given to a repeatable option, as in -c 12 -c 15 or -c 12,15."""
    items = split_commas(values)
    if items is None:
        return None
    wrong = next((item for item in items if not item.isdigit()), None)
    if wrong is not None:
        raise typer.BadParameter(f"ids are whole numbers, not {wrong!r}", param_hint=option)
    return [int(item) for item in items]


def _check_seconds(value: float | None) -> float | None:
    if value is not None and parse_seconds(str(value)) is None:
        raise typer.BadParameter(f"must be a number of seconds greater than 0, not {value:g}")
    return value


IntervalOption = Annotated[
    float,
    typer.Option(
        "--interval", metavar="SECONDS", callback=_check_seconds, help="Seconds between two checks of the status."
    ),
]
WaitTimeoutOption = Annotated[
    float | None,
    typer.Option(
        "--wait-timeout",
        metavar="SECONDS",
        callback=_check_seconds,
        show_default=False,
        help="Stop waiting after this many seconds, with exit code 12; the work goes on on the server. "
        "No limit by default.",
    ),
]


_AGE = re.compile(r"(\d+)([mhdw])")
_AGE_UNITS = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
MOMENT_FORMS = "a date (2026-12-01), a time (2026-12-01T09:00, 2026-12-01T09:00+03:00) or an age (30m, 24h, 7d, 2w)"


def parse_moment(value: str | None) -> date | datetime | None:
    """A bound of a date range as the CLI takes it.

    An age counts back from now. A date stays a date, so the server covers the whole day in its own time zone. A
    time without an offset is in this computer's time zone, as a person typing it means.
    """
    if value is None:
        return None
    text = value.strip()
    if age := _AGE.fullmatch(text.lower()):
        return datetime.now().astimezone() - timedelta(**{_AGE_UNITS[age.group(2)]: int(age.group(1))})
    try:
        if len(text) == len("2026-12-01"):
            return date.fromisoformat(text)
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise typer.BadParameter(f"use {MOMENT_FORMS}, not {value!r}") from None
    return moment if moment.tzinfo is not None else moment.astimezone()


SinceOption = Annotated[
    str | None,
    typer.Option(
        "--since",
        metavar="WHEN",
        show_default=False,
        help=f"Only from this moment on: {MOMENT_FORMS}.",
    ),
]
UntilOption = Annotated[
    str | None,
    typer.Option(
        "--until",
        metavar="WHEN",
        show_default=False,
        help="Only up to this moment, in the same forms as --since; a date includes the whole day.",
    ),
]


def moment_range(since: str | None, until: str | None) -> tuple[date | datetime | None, date | datetime | None]:
    """Parse --since and --until, naming the option a bad value came from."""
    bounds = []
    for name, value in (("--since", since), ("--until", until)):
        try:
            bounds.append(parse_moment(value))
        except typer.BadParameter as error:
            error.param_hint = name
            raise
    return bounds[0], bounds[1]
