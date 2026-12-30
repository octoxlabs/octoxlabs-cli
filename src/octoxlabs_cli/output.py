"""How commands write their results and messages.

Results go to standard output, in the format the user chose; messages, warnings and errors go to standard error, so
that the output can always be piped. When no format is chosen, people at a terminal get tables and programs reading
the output get JSON.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from enum import Enum, StrEnum
from typing import Any, TextIO

from rich.console import Console, RenderableType
from rich.table import Table
from rich.text import Text

from octoxlabs_cli.errors import Failure


class OutputFormat(StrEnum):
    """The formats results can be written in."""

    TABLE = "table"
    JSON = "json"
    JSONL = "jsonl"


@dataclasses.dataclass(frozen=True, slots=True)
class Column:
    """A column of a table: the key of the value in each row, and its heading."""

    key: str
    header: str | None = None

    @property
    def title(self) -> str:
        """The column's heading."""
        return self.header or self.key


class Output:
    """Writes results to standard output and messages to standard error."""

    def __init__(self, output_format: OutputFormat, *, stdout: TextIO | None = None, stderr: TextIO | None = None):
        self.format = output_format
        self._stdout = stdout
        self._stderr = stderr

    @classmethod
    def choose(cls, output_format: OutputFormat | None) -> Output:
        """Use the chosen format, or tables at a terminal and JSON otherwise."""
        if output_format is None:
            output_format = OutputFormat.TABLE if sys.stdout.isatty() else OutputFormat.JSON
        return cls(output_format)

    @property
    def stdout(self) -> TextIO:
        """The stream results are written to."""
        return self._stdout or sys.stdout

    @property
    def stderr(self) -> TextIO:
        """The stream messages are written to."""
        return self._stderr or sys.stderr

    def object(
        self, data: Mapping[str, Any], *, summary: str | None = None, view: RenderableType | None = None
    ) -> None:
        """Write one result. As a table, it is the summary sentence when there is one, else ``view`` when there is
        one, else a key-value table."""
        if self.format is OutputFormat.TABLE:
            if summary is not None:
                self._console().print(summary, markup=False, highlight=False)
                return
            if view is not None:
                self._console().print(view)
                return
            table = Table(show_header=False, box=None, pad_edge=False)
            table.add_column(style="bold")
            table.add_column()
            for key, value in data.items():
                table.add_row(key, format_cell(value))
            self._console().print(table)
        else:
            self._write_json(data, indent=2 if self.format is OutputFormat.JSON else None)

    def rows(self, rows: Iterable[Mapping[str, Any]], columns: Sequence[Column]) -> int:
        """Write a list of results and return how many there were. JSON Lines are written as they come."""
        if self.format is OutputFormat.JSONL:
            count = 0
            for row in rows:
                self._write_json(row, indent=None)
                count += 1
            return count
        materialized = list(rows)
        if self.format is OutputFormat.JSON:
            self._write_json(materialized, indent=2)
        else:
            self._console().print(table_of(materialized, columns))
        return len(materialized)

    @contextmanager
    def progress(self, text: str) -> Iterator[Progress]:
        """Show a line of progress on standard error while the block runs, at a terminal only.

        Programs reading the output get no progress lines; they get the result when the block is done.
        """
        if not self.stderr.isatty():
            yield Progress()
            return
        with self._console(stderr=True).status(text) as status:
            yield Progress(status.update)

    def message(self, text: str) -> None:
        """Tell the user something that is not a result."""
        self._console(stderr=True).print(text, markup=False, highlight=False)

    def warning(self, text: str) -> None:
        """Warn the user."""
        self._console(stderr=True).print(Text.assemble(("Warning: ", "bold yellow"), text))

    def failure(self, failure: Failure) -> None:
        """Report the error that ended the command."""
        console = self._console(stderr=True)
        console.print(Text.assemble(("Error: ", "bold red"), failure.message))
        if failure.hint:
            for line in failure.hint.splitlines():
                console.print(Text.assemble(("Hint: ", "bold"), line))

    def _console(self, *, stderr: bool = False) -> Console:
        # soft_wrap: messages keep their lines whole, for programs that read them; tables still fit the width.
        return Console(file=self.stderr if stderr else self.stdout, soft_wrap=True)

    def _write_json(self, data: Any, *, indent: int | None) -> None:
        self.stdout.write(json.dumps(data, indent=indent, ensure_ascii=False, default=_json_default))
        self.stdout.write("\n")


class Progress:
    """The progress line of :meth:`Output.progress`; updating it does nothing when no line is shown."""

    def __init__(self, show: Callable[[str], None] | None = None) -> None:
        self._show = show

    def update(self, text: str) -> None:
        if self._show is not None:
            self._show(text)


def table_of(rows: Iterable[Mapping[str, Any]], columns: Sequence[Column], *, title: str | None = None) -> Table:
    """The rows as a table, for a result that shows several."""
    table = Table(*(column.title for column in columns), title=title, title_justify="left")
    for row in rows:
        table.add_row(*(format_cell(row.get(column.key)) for column in columns))
    return table


def format_duration(duration: timedelta, *, seconds: bool = False) -> str:
    """A duration as ``3d 4h 5m``; with ``seconds``, as ``9m 28s`` or ``1h 12m 5s``."""
    total = max(int(duration.total_seconds()), 0)
    minutes, rest = divmod(total, 60)
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    parts = [(days, "d"), (hours, "h"), (minutes, "m")] + ([(rest, "s")] if seconds else [])
    return " ".join(f"{value}{unit}" for value, unit in parts if value) or ("0s" if seconds else "0m")


def format_cell(value: Any) -> str:
    """Show a value in a table cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        # Tables are for people: local time, without the offset. JSON keeps the full timestamp.
        local = value.astimezone() if value.tzinfo is not None else value
        return local.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, list | tuple | set | frozenset):
        return ", ".join(format_cell(item) for item in value)
    if isinstance(value, Mapping):
        return json.dumps(value, ensure_ascii=False, default=_json_default)
    return str(value)


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, set | frozenset):
        return sorted(value, key=str)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    raise TypeError(f"{type(value).__name__} is not JSON serializable")
