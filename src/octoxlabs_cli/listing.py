"""Lists of records: how many to fetch, and saying when there are more than were shown.

A list command shows the first :data:`DEFAULT_LIMIT` records by default, up to ``--limit N`` with that option, and
every record with ``--all``. Records are fetched page by page as they are written, so ``--all`` with JSON Lines output
streams any number of them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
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
        help=f"Show at most this many records; {DEFAULT_LIMIT} by default.",
    ),
]
AllOption = Annotated[bool, typer.Option("--all", help="Show every record. Combine with -o jsonl to stream them.")]


def resolve_limit(limit: int | None, fetch_all: bool) -> int | None:
    """The number of records to show, or ``None`` for all of them."""
    if fetch_all and limit is not None:
        raise typer.BadParameter("use either --limit or --all, not both", param_hint="--limit")
    if fetch_all:
        return None
    return DEFAULT_LIMIT if limit is None else limit


class Listing(Generic[T]):
    """Records fetched page by page, up to a limit. ``total`` is the server's count, known after the first page."""

    def __init__(self, fetch: Callable[[int, int], Page[T]], *, limit: int | None) -> None:
        self._fetch = fetch
        self._limit = limit
        self.total: int | None = None

    def __iter__(self) -> Iterator[T]:
        size = PAGE_SIZE if self._limit is None else min(self._limit, PAGE_SIZE)
        shown = 0
        page_number = 1
        while True:
            page = self._fetch(page_number, size)
            self.total = page.count
            for item in page.items:
                if self._limit is not None and shown >= self._limit:
                    return
                yield item
                shown += 1
            if not page.items or not page.has_next or (self._limit is not None and shown >= self._limit):
                return
            page_number += 1


def mention_more(out: Output, listing: Listing[T], shown: int, noun: str) -> None:
    """Say on standard error that the list was cut short, so that people and agents know to ask for more."""
    if listing.total is not None and shown < listing.total:
        out.message(f"Showing {shown} of {listing.total} {noun}. Use --limit N or --all to see more.")
