from __future__ import annotations

import pytest

from octoxlabs_cli.errors import ExitCode
from tests.conftest import run


@pytest.fixture(autouse=True)
def wide(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")


@pytest.mark.parametrize(
    "command",
    [[], ["devices"], ["devices", "search"], ["pqc"], ["settings", "smtp", "update"], ["ping"]],
)
def test_help_shows_what_help_after_the_command_shows(command: list[str]) -> None:
    shown = run("help", *command)
    expected = run(*command, "--help")

    assert shown.exit_code == 0, shown.stderr
    assert shown.stdout == expected.stdout


@pytest.mark.parametrize(
    ("command", "message", "hint"),
    [
        (["nope"], "octoxlabs has no command 'nope'", "octoxlabs --help"),
        (["devices", "nope"], "octoxlabs devices has no command 'nope'", "octoxlabs devices --help"),
        (["ping", "nope"], "octoxlabs ping has no command 'nope'", "octoxlabs ping --help"),
    ],
)
def test_help_of_a_command_that_does_not_exist(command: list[str], message: str, hint: str) -> None:
    result = run("help", *command)

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr
    assert f"List its commands with: {hint}" in result.stderr


def test_help_is_listed_with_the_setup_commands() -> None:
    result = run("--help")

    assert "Show the help of the CLI, of a command, or of a topic." in result.stdout


def test_help_explains_the_query_syntax() -> None:
    result = run("help", "query-syntax")

    assert result.exit_code == 0, result.stderr
    for text in ("Query syntax", "FIELD ~ text", "IN [[a, b]]", "Nested queries", "octoxlabs devices fields"):
        assert text in result.stdout
    assert "the examples use device fields" not in result.stdout


def test_help_lists_its_topics() -> None:
    result = run("help", "--help")

    assert "query-syntax" in result.stdout
