from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from packaging.version import Version

from octoxlabs_cli import prompts, updates
from octoxlabs_cli.commands import upgrade
from octoxlabs_cli.errors import ExitCode
from octoxlabs_cli.updates import CheckCache, Installation, InstallMethod, UpdateCheckError
from tests.conftest import run

PIPX = Installation(method=InstallMethod.PIPX, command=("pipx", "upgrade", "octoxlabs-cli"), automatic=True)
HOMEBREW = Installation(
    method=InstallMethod.HOMEBREW,
    prepare=("brew", "update"),
    command=("brew", "upgrade", "octoxlabs/tap/octoxlabs-cli"),
    automatic=True,
    python="/opt/homebrew/opt/octoxlabs-cli/libexec/bin/python",
)
SYSTEM = Installation(
    method=InstallMethod.OTHER,
    command=("/usr/bin/python3", "-m", "pip", "install", "--upgrade", "octoxlabs-cli"),
    automatic=False,
)


@pytest.fixture
def versions(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Set the running version, the newest one on PyPI, and how the CLI was installed."""

    def set_versions(
        current: str, latest: str | Exception, installation: Installation = PIPX, installed: str | None = ""
    ) -> mock.Mock:
        """``installed`` is the version found after upgrading: ``latest`` unless given, ``None`` if unreadable.

        Returns the mock that reads the installed version.
        """
        monkeypatch.setattr(upgrade, "current_version", lambda: Version(current))
        after = installed if installed != "" else (latest if isinstance(latest, str) else current)
        installed_version = mock.Mock(return_value=Version(after) if after else None)
        monkeypatch.setattr(upgrade, "installed_version", installed_version)
        monkeypatch.setattr(upgrade, "detect_installation", lambda prerelease: installation)
        if isinstance(latest, Exception):
            monkeypatch.setattr(upgrade, "latest_version", mock.Mock(side_effect=latest))
        else:
            monkeypatch.setattr(upgrade, "latest_version", lambda prerelease, timeout: Version(latest))
        return installed_version

    return set_versions


@pytest.fixture
def subprocess_run() -> Any:
    with mock.patch(
        "octoxlabs_cli.commands.upgrade.subprocess.run", return_value=subprocess.CompletedProcess([], 0)
    ) as run_:
        yield run_


def test_nothing_to_do_on_the_latest_version(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.2.0", "0.2.0")

    result = run("upgrade", "-o", "table")

    assert result.exit_code == 0
    assert result.stdout.strip() == "octoxlabs-cli 0.2.0 is the latest version"
    subprocess_run.assert_not_called()


def test_check_reports_without_changing_anything(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0")

    result = run("upgrade", "--check", "-o", "json")

    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "current": "0.1.0",
        "latest": "0.2.0",
        "update_available": True,
        "install_method": "pipx",
        "command": "pipx upgrade octoxlabs-cli",
    }
    subprocess_run.assert_not_called()


def test_check_as_a_sentence(versions: Any) -> None:
    versions("0.1.0", "0.2.0")
    result = run("upgrade", "--check", "-o", "table")
    assert "octoxlabs-cli 0.2.0 is available; you have 0.1.0. Upgrade it with: pipx upgrade octoxlabs-cli" in (
        result.stdout
    )


def test_upgrade_runs_the_installation_command(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0")

    result = run("upgrade", "--yes", "-o", "json")

    assert result.exit_code == 0
    assert json.loads(result.stdout)["upgraded"] is True
    assert json.loads(result.stdout)["installed"] == "0.2.0"
    assert "Running: pipx upgrade octoxlabs-cli" in result.stderr
    assert subprocess_run.call_args.args[0] == ("pipx", "upgrade", "octoxlabs-cli")


def test_an_upgrade_that_changed_nothing_fails(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0", installed="0.1.0")

    result = run("upgrade", "--yes", "-o", "json")

    assert result.exit_code == ExitCode.ERROR
    assert result.stdout == ""
    assert "'pipx upgrade octoxlabs-cli' finished, but octoxlabs-cli is still 0.1.0" in result.stderr
    assert "Try again later." in result.stderr


def test_a_homebrew_upgrade_updates_the_formulae_first(versions: Any, subprocess_run: mock.Mock) -> None:
    installed_version = versions("1.0.0", "1.1.0", installation=HOMEBREW)

    result = run("upgrade", "--yes", "-o", "json")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["command"] == "brew update && brew upgrade octoxlabs/tap/octoxlabs-cli"
    assert "Running: brew update && brew upgrade octoxlabs/tap/octoxlabs-cli" in result.stderr
    assert [call.args[0] for call in subprocess_run.call_args_list] == [
        ("brew", "update"),
        ("brew", "upgrade", "octoxlabs/tap/octoxlabs-cli"),
    ]
    installed_version.assert_called_once_with("/opt/homebrew/opt/octoxlabs-cli/libexec/bin/python")


def test_a_homebrew_formula_behind_pypi(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("1.0.0", "1.1.0", installation=HOMEBREW, installed="1.0.0")

    result = run("upgrade", "--yes", "-o", "json")

    assert result.exit_code == ExitCode.ERROR
    assert "The Homebrew formula follows each release on PyPI about a day later." in result.stderr


def test_a_failed_homebrew_update_stops_the_upgrade(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("1.0.0", "1.1.0", installation=HOMEBREW)
    subprocess_run.return_value = subprocess.CompletedProcess([], 1)

    result = run("upgrade", "--yes", "-o", "json")

    assert result.exit_code == ExitCode.ERROR
    assert "'brew update' failed with exit code 1" in result.stderr
    assert subprocess_run.call_count == 1


def test_an_upgrade_whose_result_cannot_be_read(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0", installed=None)

    result = run("upgrade", "--yes", "-o", "table")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "Upgraded octoxlabs-cli from 0.1.0 to 0.2.0\n"


def test_installed_version_reads_a_new_process(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="0.3.0\n")

    monkeypatch.setattr("octoxlabs_cli.updates.subprocess.run", fake_run)
    assert updates.installed_version() == Version("0.3.0")
    assert calls[0][0] == sys.executable
    assert updates.installed_version("/opt/homebrew/opt/octoxlabs-cli/libexec/bin/python") == Version("0.3.0")
    assert calls[1][0] == "/opt/homebrew/opt/octoxlabs-cli/libexec/bin/python"


@pytest.mark.parametrize(
    "outcome",
    [
        subprocess.CompletedProcess([], 1, stdout=""),
        subprocess.CompletedProcess([], 0, stdout="not a version\n"),
        OSError("no python"),
        subprocess.TimeoutExpired("python", 30),
    ],
)
def test_installed_version_unknown(monkeypatch: pytest.MonkeyPatch, outcome: Any) -> None:
    monkeypatch.setattr("octoxlabs_cli.updates.subprocess.run", mock.Mock(side_effect=[outcome]))
    assert updates.installed_version() is None


def test_upgrade_records_the_check(versions: Any, tmp_path: Path) -> None:
    versions("0.2.0", "0.2.0")
    run("upgrade")
    cache = CheckCache.default({"XDG_CACHE_HOME": str(tmp_path / "cache")})
    assert cache.get(prerelease=False, now=time.time()) == Version("0.2.0")


def test_upgrade_asks_first_at_a_terminal(
    versions: Any, subprocess_run: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    versions("0.1.0", "0.2.0")
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)

    declined = run("upgrade", stdin="n\n")
    accepted = run("upgrade", stdin="y\n")

    assert declined.exit_code == 1
    assert accepted.exit_code == 0
    assert "Upgrade octoxlabs-cli from 0.1.0 to 0.2.0 by running 'pipx upgrade octoxlabs-cli'?" in accepted.stderr
    assert subprocess_run.call_count == 1


def test_upgrade_without_a_terminal_needs_yes(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0")

    result = run("upgrade")

    assert result.exit_code == ExitCode.USAGE
    assert "Pass --yes to upgrade." in result.stderr
    subprocess_run.assert_not_called()


def test_installations_it_must_not_change_get_the_command(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0", SYSTEM)

    result = run("upgrade", "--yes")

    assert result.exit_code == ExitCode.ERROR
    assert "is not upgraded automatically" in result.stderr
    assert "Upgrade it with: /usr/bin/python3 -m pip install --upgrade octoxlabs-cli" in result.stderr
    subprocess_run.assert_not_called()


def test_a_failed_upgrade_command(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0")
    subprocess_run.return_value = subprocess.CompletedProcess([], 3)

    result = run("upgrade", "--yes")

    assert result.exit_code == ExitCode.ERROR
    assert "'pipx upgrade octoxlabs-cli' failed with exit code 3" in result.stderr


def test_a_missing_upgrade_tool(versions: Any, subprocess_run: mock.Mock) -> None:
    versions("0.1.0", "0.2.0")
    subprocess_run.side_effect = FileNotFoundError(2, "No such file or directory")

    result = run("upgrade", "--yes")

    assert result.exit_code == ExitCode.ERROR
    assert "Could not run 'pipx upgrade octoxlabs-cli'" in result.stderr


def test_pypi_cannot_be_reached(versions: Any) -> None:
    versions("0.1.0", UpdateCheckError("offline"))

    result = run("upgrade")

    assert result.exit_code == ExitCode.CONNECTION
    assert "Could not look for a new version on PyPI: offline" in result.stderr
    assert "pypi.org" in result.stderr


def test_can_prompt_follows_standard_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("octoxlabs_cli.prompts.sys.stdin", mock.Mock(**{"isatty.return_value": True}))
    assert prompts.can_prompt() is True
