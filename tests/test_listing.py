from __future__ import annotations

import io

import pytest
import typer

from octoxlabs_cli.listing import DEFAULT_LIMIT, Window, choose_window, mention_more
from octoxlabs_cli.output import Output, OutputFormat


@pytest.mark.parametrize(
    ("limit", "fetch_all", "page", "window"),
    [
        (None, False, None, Window(DEFAULT_LIMIT, 1)),
        (50, False, None, Window(50, 1)),
        (None, True, None, Window(None, 1)),
        (None, False, 3, Window(DEFAULT_LIMIT, 3)),
        (500, False, 2, Window(500, 2)),
        (900, False, 1, Window(900, 1)),
    ],
)
def test_choose_window(limit: int | None, fetch_all: bool, page: int | None, window: Window) -> None:
    assert choose_window(limit, fetch_all, page) == window


@pytest.mark.parametrize(
    ("limit", "fetch_all", "page", "message"),
    [
        (5, True, None, "use either --limit or --all"),
        (None, True, 2, "use either --page or --all"),
        (501, False, 2, "pages hold at most 500 records"),
    ],
)
def test_choose_window_refuses(limit: int | None, fetch_all: bool, page: int | None, message: str) -> None:
    with pytest.raises(typer.BadParameter, match=message):
        choose_window(limit, fetch_all, page)


def test_window_offset() -> None:
    assert Window(20, 3).offset == 40
    assert Window(None).offset == 0


@pytest.mark.parametrize(
    ("window", "total", "shown", "message"),
    [
        (Window(20), 78, 20, "Showing 20 of 78 devices. Use --page 2, --limit N or --all to see more.\n"),
        (Window(20), 15, 15, ""),
        (Window(None), 78, 78, ""),
        (Window(20), None, 0, ""),
        (Window(20, 3), 58, 18, "Showing 41-58 of 58 devices.\n"),
        (Window(20, 2), 78, 20, "Showing 21-40 of 78 devices. Use --page 3 to see more.\n"),
        (Window(20, 5), 78, 0, "Page 5 is past the end: there are 78 devices, 20 a page.\n"),
    ],
)
def test_mention_more(window: Window, total: int | None, shown: int, message: str) -> None:
    stderr = io.StringIO()
    mention_more(Output(OutputFormat.JSON, stderr=stderr), total, shown, "devices", window)
    assert stderr.getvalue() == message
