from __future__ import annotations

import json
import logging
import runpy
import sys
from unittest import mock

import octoxlabs
import pytest
import responses
from typer import rich_utils
from typer.core import TyperGroup

from octoxlabs_cli import __version__
from octoxlabs_cli.app import RootGroup, _configure_logging, _StderrHandler, widen_piped_help
from octoxlabs_cli.errors import ExitCode
from octoxlabs_cli.updates import UpdateCheckError, UpdateNotice
from tests.conftest import PING_URL, run


def test_help_lists_commands_environment_variables_and_exit_codes() -> None:
    result = run("--help")
    assert result.exit_code == 0
    for text in ("ping", "OCTOXLABS_URL", "OCTOXLABS_TOKEN", "Exit codes", "permission denied"):
        assert text in result.stdout


def test_help_tells_scripts_and_agents_how_the_cli_behaves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("--help")

    assert result.exit_code == 0
    for text in (
        "Scripts and agents",
        "octoxlabs doctor",
        "-o jsonl",
        "Hint:",
        "--yes",
        "octoxlabs help query-syntax",
    ):
        assert text in result.stdout


def test_no_arguments_show_the_help() -> None:
    result = run()
    assert result.exit_code == ExitCode.USAGE
    assert "Usage" in result.output


@pytest.mark.parametrize("option", ["--version", "-v"])
def test_version(option: str) -> None:
    result = run(option)
    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        f"octoxlabs-cli {__version__}",
        f"octoxlabs SDK {octoxlabs.__version__}",
        f"Python {sys.version.split()[0]}",
    ]


def test_an_unknown_command_is_a_usage_error() -> None:
    result = run("nope")
    assert result.exit_code == ExitCode.USAGE
    assert "No such command" in result.stderr


@pytest.mark.usefixtures("configured", "token_exchange")
def test_commands_end_with_the_update_notice(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, json={"pong": "ok"})
    with (
        mock.patch.object(UpdateNotice, "wanted", return_value=True),
        mock.patch.object(UpdateNotice, "start") as start,
        mock.patch.object(UpdateNotice, "finish") as finish,
    ):
        result = run("ping")
    assert result.exit_code == 0
    start.assert_called_once_with()
    finish.assert_called_once_with()


def test_upgrade_does_not_show_the_update_notice() -> None:
    with (
        mock.patch.object(UpdateNotice, "wanted", return_value=True),
        mock.patch.object(UpdateNotice, "start") as start,
        mock.patch("octoxlabs_cli.commands.upgrade.latest_version", side_effect=UpdateCheckError("offline")),
    ):
        run("upgrade")
    start.assert_not_called()


@pytest.mark.parametrize("value", ["0", "-2", "nan", "soon"])
def test_an_invalid_timeout_is_a_usage_error(value: str) -> None:
    result = run("--timeout", value, "ping")
    assert result.exit_code == ExitCode.USAGE
    assert "--timeout" in result.stderr


@pytest.mark.usefixtures("configured", "token_exchange")
def test_the_timeout_option_reaches_the_client(mocked: responses.RequestsMock) -> None:
    mocked.get(PING_URL, json={"pong": "ok"})
    with mock.patch("octoxlabs_cli.state.OctoxLabs", wraps=octoxlabs.OctoxLabs) as client_class:
        result = run("--timeout", "4.5", "ping")
    assert result.exit_code == 0
    assert client_class.call_args.kwargs["timeout"] == 4.5


@pytest.mark.usefixtures("configured", "token_exchange")
@pytest.mark.parametrize("enable", ["--debug", "OCTOXLABS_DEBUG"])
def test_debug_logs_requests_to_standard_error(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch, enable: str
) -> None:
    mocked.get(PING_URL, json={"pong": "ok"})
    args = [enable] if enable.startswith("--") else []
    if not args:
        monkeypatch.setenv(enable, "true")

    result = run(*args, "ping")

    assert result.exit_code == 0
    assert json.loads(result.stdout)["ok"] is True
    assert f"DEBUG octoxlabs: GET {PING_URL} -> 200" in result.stderr


@pytest.mark.usefixtures("configured")
def test_debug_logs_why_a_command_failed(mocked: responses.RequestsMock) -> None:
    mocked.post(PING_URL.replace("ping", "token/token"), json={"detail": "Invalid token."}, status=403)
    result = run("--debug", "ping")
    assert result.exit_code == ExitCode.AUTHENTICATION
    assert "DEBUG octoxlabs_cli.app: The command failed" in result.stderr
    assert "Traceback" in result.stderr


def test_an_invalid_debug_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOXLABS_DEBUG", "maybe")
    result = run("ping")
    assert result.exit_code == ExitCode.CONFIGURATION
    assert result.stderr == "Error: OCTOXLABS_DEBUG must be true or false, not 'maybe'\n"


def test_logging_is_configured_once_per_run() -> None:
    run("--debug", "ping")
    run("--debug", "ping")
    for name in ("octoxlabs", "octoxlabs_cli"):
        logger = logging.getLogger(name)
        assert len([h for h in logger.handlers if isinstance(h, _StderrHandler)]) == 1
        assert logger.propagate is False


def test_warnings_are_shown_without_debug(capsys: pytest.CaptureFixture[str]) -> None:
    _configure_logging(debug=False)
    logging.getLogger("octoxlabs").warning("Token cache %s failed", "get")
    logging.getLogger("octoxlabs").debug("hidden")
    assert capsys.readouterr().err == "Warning: Token cache get failed\n"


def test_a_failing_log_stream_does_not_fail_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def write(self, text: str) -> int:
            raise OSError("closed")

    handler = _StderrHandler()
    handled: list[logging.LogRecord] = []
    monkeypatch.setattr(handler, "handleError", handled.append)
    monkeypatch.setattr(sys, "stderr", Broken())
    record = logging.LogRecord("octoxlabs", logging.WARNING, __file__, 1, "message", None, None)
    handler.emit(record)
    assert handled == [record]


def test_runs_as_a_module(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["octoxlabs", "--version"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_module("octoxlabs_cli", run_name="__main__")
    assert exited.value.code == 0
    assert capsys.readouterr().out.startswith(f"octoxlabs-cli {__version__}")


def test_a_closed_pipe_is_left_to_typer(monkeypatch: pytest.MonkeyPatch) -> None:
    # Typer ends the run quietly when the reader of a pipe goes away; it is not reported as a file error.
    def closed_pipe(self: object, ctx: object) -> None:
        raise BrokenPipeError

    monkeypatch.setattr(TyperGroup, "invoke", closed_pipe)

    with pytest.raises(BrokenPipeError):
        RootGroup(name="octoxlabs").invoke(mock.Mock())


@pytest.mark.parametrize(
    ("tty", "columns", "width"),
    [(False, None, 120), (True, None, None), (False, "90", None)],
)
def test_help_written_to_a_program_is_wide(
    monkeypatch: pytest.MonkeyPatch, tty: bool, columns: str | None, width: int | None
) -> None:
    monkeypatch.setattr(rich_utils, "MAX_WIDTH", None)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)
    if columns is None:
        monkeypatch.delenv("COLUMNS", raising=False)
    else:
        monkeypatch.setenv("COLUMNS", columns)

    widen_piped_help()

    assert width == rich_utils.MAX_WIDTH


def test_a_width_already_set_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rich_utils, "MAX_WIDTH", 100)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.delenv("COLUMNS", raising=False)

    widen_piped_help()

    assert rich_utils.MAX_WIDTH == 100
