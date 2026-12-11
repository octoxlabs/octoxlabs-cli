"""Lists of records: which of them to fetch, and saying where the shown ones sit among all of them.

A list command shows the first :data:`DEFAULT_LIMIT` records by default, up to ``--limit N`` with that option, and
every record with ``--all``. ``--page P`` shows the P-th page of ``--limit`` records instead of the first. Records are
fetched page by page as they are written, so ``--all`` with JSON Lines output streams any number of them.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator, Sequence
from typing import Annotated, Final, Generic, TypeVar

import typer
from octoxlabs import Page

from octoxlabs_cli.output import Output

T = TypeVar("T")

DEFAULT_LIMIT: Final = 20
PAGE_SIZE: Final = 500
"""The largest page the server serves."""

LimitOption = Annotated[
    int | None,
    typer.Option(
        "--limit",
        "-L",
        min=1,
        show_default=False,
        help=f"Show at most this many records; {DEFAULT_LIMIT} by default. With --page, the size of a page.",
    ),
]
PageOption = Annotated[
    int | None,
    typer.Option(
        "--page",
        "-p",
        min=1,
        show_default=False,
        help=f"Show this page of records, each page --limit records long ({DEFAULT_LIMIT} by default).",
    ),
]
AllOption = Annotated[bool, typer.Option("--all", help="Show every record. Combine with -o jsonl to stream them.")]


@dataclasses.dataclass(frozen=True, slots=True)
class Window:
    """The records a list shows: page ``page`` of ``limit`` records, or every record when ``limit`` is ``None``."""

    limit: int | None
    page: int = 1

    @property
    def offset(self) -> int:
        """How many records come before the first one shown."""
        return 0 if self.limit is None else (self.page - 1) * self.limit


def choose_window(limit: int | None, fetch_all: bool, page: int | None = None) -> Window:
    """The records to show, from ``--limit``, ``--all`` and ``--page``."""
    if fetch_all and limit is not None:
        raise typer.BadParameter("use either --limit or --all, not both", param_hint="--limit")
    if fetch_all and page is not None:
        raise typer.BadParameter("use either --page or --all, not both", param_hint="--page")
    if fetch_all:
        return Window(None)
    size = DEFAULT_LIMIT if limit is None else limit
    if page is not None and page > 1 and size > PAGE_SIZE:
        raise typer.BadParameter(
            f"pages hold at most {PAGE_SIZE} records; use a smaller --limit", param_hint="--limit"
        )
    return Window(size, page or 1)


def in_memory(records: Sequence[T]) -> Callable[[int, int], Page[T]]:
    """Pages of records the CLI filtered itself, for :class:`Listing`, when the server cannot filter on something."""

    def fetch(page: int, size: int) -> Page[T]:
        start = (page - 1) * size
        return Page(items=list(records[start : start + size]), count=len(records), page=page, size=size)

    return fetch


class Listing(Generic[T]):
    """The records of a window, fetched page by page. ``total`` is the server's count, known after the first page."""

    def __init__(self, fetch: Callable[[int, int], Page[T]], window: Window) -> None:
        self._fetch = fetch
        self._window = window
        self.total: int | None = None

    def __iter__(self) -> Iterator[T]:
        limit = self._window.limit
        size = PAGE_SIZE if limit is None else min(limit, PAGE_SIZE)
        # A later page is one page of the server's, so it starts where the window does.
        page_number = self._window.page
        shown = 0
        while True:
            page = self._fetch(page_number, size)
            self.total = page.count
            for item in page.items:
                if limit is not None and shown >= limit:
                    return
                yield item
                shown += 1
            if not page.items or not page.has_next or (limit is not None and shown >= limit):
                return
            page_number += 1


def mention_more(out: Output, total: int | None, shown: int, noun: str, window: Window) -> None:
    """Say on standard error where the records shown sit among all of them, so that people and agents can go on."""
    if window.limit is None or total is None:
        return
    if window.page == 1:
        if shown < total:
            out.message(f"Showing {shown} of {total} {noun}. Use --page 2, --limit N or --all to see more.")
        return
    if shown == 0:
        out.message(f"Page {window.page} is past the end: there are {total} {noun}, {window.limit} a page.")
        return
    first, last = window.offset + 1, window.offset + shown
    more = f" Use --page {window.page + 1} to see more." if last < total else ""
    out.message(f"Showing {first}-{last} of {total} {noun}.{more}")
