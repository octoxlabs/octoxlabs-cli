"""Rich text, as case descriptions and comments are stored: HTML limited to a few tags.

Commands take plain text and turn it into that HTML, or take HTML as it is with ``--html``; the server removes every
tag it does not allow. Tables show the text without the tags; JSON passes the HTML on as the server sends it.
"""

from __future__ import annotations

import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Annotated, Final

import typer

# Tags that end a line of text: paragraphs, headings, list items, line breaks and preformatted blocks.
_BLOCKS: Final = frozenset({"p", "br", "h1", "h2", "h3", "h4", "li", "pre", "ul", "ol"})
_BLANK_LINES: Final = re.compile(r"\n\s*\n")

HtmlOption = Annotated[
    bool,
    typer.Option(
        "--html", help="The text is HTML, sent as it is: paragraphs, headings, lists, links, emphasis, code."
    ),
]


def to_html(text: str) -> str:
    """Plain text as rich text: blank lines separate paragraphs, other line breaks stay, markup is escaped."""
    paragraphs = [part.strip("\n") for part in _BLANK_LINES.split(text.replace("\r\n", "\n").strip())]
    return "".join(
        f"<p>{'<br>'.join(html.escape(line) for line in paragraph.split(chr(10)))}</p>"
        for paragraph in paragraphs
        if paragraph.strip()
    )


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "li":
            self._line()
            self.parts.append("- ")
        elif tag in _BLOCKS:
            self._line()

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCKS:
            self._line()

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def _line(self) -> None:
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")


def to_text(rich_text: str) -> str:
    """Rich text as plain text: tags removed, a line per paragraph, list item and line break."""
    parser = _TextParser()
    parser.feed(rich_text)
    parser.close()
    lines = "".join(parser.parts).splitlines()
    return "\n".join(line.rstrip() for line in lines if line.strip())


def read_text(text: str | None, file: Path | None, *, option: str, file_option: str) -> str | None:
    """The text given as an argument, or read from ``file``; ``-`` reads standard input."""
    if text is not None and file is not None:
        raise typer.BadParameter(f"give either {option} or {file_option}, not both", param_hint=file_option)
    if file is None:
        return text
    return sys.stdin.read() if str(file) == "-" else file.read_text(encoding="utf-8")


def rich_text(text: str | None, file: Path | None, *, as_html: bool, option: str, file_option: str) -> str | None:
    """The rich text to send for a text option and its file option, or ``None`` when neither was given."""
    content = read_text(text, file, option=option, file_option=file_option)
    if content is None:
        return None
    return content.strip() if as_html else to_html(content)
