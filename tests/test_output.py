from __future__ import annotations

import io
import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import Enum
from typing import Any

import pytest

from octoxlabs_cli.errors import ExitCode, Failure
from octoxlabs_cli.output import Column, Output, OutputFormat, format_cell

ROWS = [
    {"name": "web-01", "ip": ["10.0.0.1", "10.0.0.2"], "online": True},
    {"name": "db-01", "ip": [], "online": False, "extra": "ignored"},
]
COLUMNS = [Column("name", "Name"), Column("ip", "IP addresses"), Column("online")]


class Color(Enum):
    RED = "red"


@dataclass
class Point:
    x: int
    y: int


def make_output(output_format: OutputFormat) -> tuple[Output, io.StringIO, io.StringIO]:
    stdout, stderr = io.StringIO(), io.StringIO()
    return Output(output_format, stdout=stdout, stderr=stderr), stdout, stderr


def test_object_as_json() -> None:
    out, stdout, stderr = make_output(OutputFormat.JSON)
    out.object({"ok": True, "when": datetime(2026, 12, 7, 10, 0, tzinfo=UTC)}, summary="ignored")
    assert json.loads(stdout.getvalue()) == {"ok": True, "when": "2026-12-07T10:00:00+00:00"}
    assert stdout.getvalue().startswith("{\n  ")
    assert stderr.getvalue() == ""


def test_object_as_json_lines() -> None:
    out, stdout, _ = make_output(OutputFormat.JSONL)
    out.object({"ok": True, "name": "güvenlik"})
    assert stdout.getvalue() == '{"ok": true, "name": "güvenlik"}\n'


def test_object_as_a_summary() -> None:
    out, stdout, _ = make_output(OutputFormat.TABLE)
    out.object({"ok": True}, summary="Connected to [https://octox.test]")
    assert stdout.getvalue() == "Connected to [https://octox.test]\n"


def test_object_as_a_key_value_table() -> None:
    out, stdout, _ = make_output(OutputFormat.TABLE)
    out.object({"name": "web-01", "online": True})
    lines = stdout.getvalue().splitlines()
    assert lines[0].split() == ["name", "web-01"]
    assert lines[1].split() == ["online", "yes"]


def test_rows_as_json() -> None:
    out, stdout, _ = make_output(OutputFormat.JSON)
    assert out.rows(ROWS, COLUMNS) == 2
    assert json.loads(stdout.getvalue()) == ROWS


def test_rows_as_json_lines_are_written_as_they_come() -> None:
    out, stdout, _ = make_output(OutputFormat.JSONL)
    written: list[str] = []

    def rows() -> Iterator[dict[str, Any]]:
        for row in ROWS:
            yield row
            written.append(stdout.getvalue())

    assert out.rows(rows(), COLUMNS) == 2
    assert written[0].count("\n") == 1
    assert [json.loads(line) for line in stdout.getvalue().splitlines()] == ROWS


def test_rows_as_a_table() -> None:
    out, stdout, _ = make_output(OutputFormat.TABLE)
    assert out.rows(ROWS, COLUMNS) == 2
    table = stdout.getvalue()
    assert "IP addresses" in table
    assert "online" in table
    assert "10.0.0.1, 10.0.0.2" in table
    assert "extra" not in table


def test_no_rows() -> None:
    out, stdout, _ = make_output(OutputFormat.JSON)
    assert out.rows([], COLUMNS) == 0
    assert json.loads(stdout.getvalue()) == []


def test_column_title() -> None:
    assert Column("ip").title == "ip"
    assert Column("ip", "IP").title == "IP"


def test_messages_go_to_standard_error() -> None:
    out, stdout, stderr = make_output(OutputFormat.JSON)
    out.message("Fetching [devices]")
    out.warning("Slow server")
    assert stdout.getvalue() == ""
    assert stderr.getvalue() == "Fetching [devices]\nWarning: Slow server\n"


def test_failure_with_hints() -> None:
    out, stdout, stderr = make_output(OutputFormat.JSON)
    out.failure(Failure("Something broke", ExitCode.ERROR, "First hint\nSecond hint"))
    assert stdout.getvalue() == ""
    assert stderr.getvalue() == "Error: Something broke\nHint: First hint\nHint: Second hint\n"


def test_failure_without_a_hint() -> None:
    out, _, stderr = make_output(OutputFormat.TABLE)
    out.failure(Failure("Something broke", ExitCode.ERROR))
    assert stderr.getvalue() == "Error: Something broke\n"


def test_long_messages_are_not_wrapped() -> None:
    out, _, stderr = make_output(OutputFormat.TABLE)
    out.failure(Failure("word " * 40, ExitCode.ERROR))
    assert stderr.getvalue().count("\n") == 1


@pytest.mark.parametrize(("tty", "expected"), [(True, OutputFormat.TABLE), (False, OutputFormat.JSON)])
def test_choose_depends_on_the_terminal(monkeypatch: pytest.MonkeyPatch, tty: bool, expected: OutputFormat) -> None:
    monkeypatch.setattr("sys.stdout.isatty", lambda: tty)
    assert Output.choose(None).format is expected


def test_choose_keeps_an_explicit_format(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert Output.choose(OutputFormat.JSONL).format is OutputFormat.JSONL


def test_default_streams_are_the_process_streams(capsys: pytest.CaptureFixture[str]) -> None:
    out = Output(OutputFormat.JSON)
    out.object({"ok": True})
    out.message("note")
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"ok": True}
    assert captured.err == "note\n"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        (True, "yes"),
        (False, "no"),
        (0, "0"),
        ("text", "text"),
        (datetime(2026, 12, 7, 10, 30, 15, 123), "2026-12-07 10:30:15"),
        (Color.RED, "red"),
        (["a", 1, None], "a, 1, "),
        (("a", "b"), "a, b"),
        ({"key": "değer"}, '{"key": "değer"}'),
    ],
)
def test_format_cell(value: Any, expected: str) -> None:
    assert format_cell(value) == expected


def test_format_cell_shows_aware_timestamps_in_local_time() -> None:
    value = datetime(2026, 12, 7, 10, 30, 15, tzinfo=UTC)
    assert format_cell(value) == value.astimezone().strftime("%Y-%m-%d %H:%M:%S")


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_progress_is_shown_at_a_terminal() -> None:
    stderr = Terminal()
    out = Output(OutputFormat.JSON, stdout=io.StringIO(), stderr=stderr)
    with out.progress("Discovery 7: waiting") as progress:
        progress.update("Discovery 7: running, 40%")
    assert "Discovery 7" in stderr.getvalue()


def test_progress_is_silent_for_programs() -> None:
    out, _, stderr = make_output(OutputFormat.JSON)
    with out.progress("Discovery 7: waiting") as progress:
        progress.update("Discovery 7: running, 40%")
    assert stderr.getvalue() == ""


def test_json_conversions() -> None:
    out, stdout, _ = make_output(OutputFormat.JSONL)
    out.object(
        {
            "date": date(2026, 12, 7),
            "enum": Color.RED,
            "set": frozenset({"b", "a"}),
            "dataclass": Point(1, 2),
        }
    )
    assert json.loads(stdout.getvalue()) == {
        "date": "2026-12-07",
        "enum": "red",
        "set": ["a", "b"],
        "dataclass": {"x": 1, "y": 2},
    }


@pytest.mark.parametrize("value", [object(), Point])
def test_unknown_types_are_not_serialized(value: object) -> None:
    out, _, _ = make_output(OutputFormat.JSON)
    with pytest.raises(TypeError, match="not JSON serializable"):
        out.object({"value": value})
