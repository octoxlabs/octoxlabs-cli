"""Rich text: plain text to HTML for case descriptions and comments, and back for tables."""

from __future__ import annotations

import pytest

from octoxlabs_cli.richtext import to_html, to_text


@pytest.mark.parametrize(
    ("text", "html"),
    [
        ("One line", "<p>One line</p>"),
        ("a\nb\n\n\nc", "<p>a<br>b</p><p>c</p>"),
        ("a\r\n\r\nb", "<p>a</p><p>b</p>"),
        ("<script>&", "<p>&lt;script&gt;&amp;</p>"),
        ("  \n\n ", ""),
    ],
)
def test_to_html(text: str, html: str) -> None:
    assert to_html(text) == html


@pytest.mark.parametrize(
    ("html", "text"),
    [
        ("<p>a<br>b</p><p>c &amp; d</p>", "a\nb\nc & d"),
        ("<h2>Steps</h2><ol><li>one</li><li><b>two</b></li></ol>", "Steps\n- one\n- two"),
        ("<pre>x  \ny</pre>", "x\ny"),
        ("plain", "plain"),
        ("", ""),
    ],
)
def test_to_text(html: str, text: str) -> None:
    assert to_text(html) == text
