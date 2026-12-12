from __future__ import annotations

import io
import json
import os
import sys
import time
from importlib import metadata
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
import requests
import responses
from packaging.version import Version

from octoxlabs_cli import updates
from octoxlabs_cli.errors import CLIError
from octoxlabs_cli.updates import (
    CHECK_INTERVAL,
    PYPI_URL,
    CheckCache,
    InstallMethod,
    UpdateCheckError,
    UpdateNotice,
    detect_installation,
    latest_version,
)

FILE = [{"filename": "octoxlabs_cli.whl", "yanked": False}]


def releases(**versions: list[dict[str, Any]]) -> dict[str, Any]:
    return {"info": {}, "releases": {version.replace("_", "."): files for version, files in versions.items()}}


# -- Installation ------------------------------------------------------------------------------------------------


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Pretend the CLI runs from ``prefix``, installed from PyPI (not editable)."""

    def install(prefix: str, *, base_prefix: str = "/usr", windows: bool = False) -> None:
        monkeypatch.setattr(sys, "prefix", prefix)
        monkeypatch.setattr(sys, "base_prefix", base_prefix)
        monkeypatch.setattr(updates, "_WINDOWS", windows)
        monkeypatch.setattr(updates, "_is_editable", lambda: False)

    return install


def test_pipx_installation(installed: Any) -> None:
    installed("/home/me/.local/share/pipx/venvs/octoxlabs-cli")

    installation = detect_installation(prerelease=False)

    assert installation.method is InstallMethod.PIPX
    assert installation.command == ("pipx", "upgrade", "octoxlabs-cli", "--pip-args=--no-cache-dir")
    assert installation.automatic


def test_pipx_installation_of_a_prerelease(installed: Any) -> None:
    installed("/home/me/.local/share/pipx/venvs/octoxlabs-cli")
    assert detect_installation(prerelease=True).command == (
        "pipx",
        "upgrade",
        "octoxlabs-cli",
        "--pip-args=--pre --no-cache-dir",
    )


def test_uv_installation(installed: Any) -> None:
    installed("/home/me/.local/share/uv/tools/octoxlabs-cli")

    installation = detect_installation(prerelease=True)

    assert installation.method is InstallMethod.UV
    assert installation.command == ("uv", "tool", "upgrade", "octoxlabs-cli", "--prerelease", "allow")
    assert installation.automatic


def test_virtualenv_installation(installed: Any) -> None:
    installed("/srv/app/.venv")

    installation = detect_installation(prerelease=False)

    assert installation.method is InstallMethod.VIRTUALENV
    assert installation.command == (
        sys.executable,
        "-m",
        "pip",
        "install",
        "--upgrade",
        "octoxlabs-cli",
        "--no-cache-dir",
    )
    assert installation.automatic


def test_system_installation_is_not_upgraded_automatically(installed: Any) -> None:
    installed("/usr", base_prefix="/usr")

    installation = detect_installation(prerelease=True)

    assert installation.method is InstallMethod.OTHER
    assert installation.command[-2:] == ("--pre", "--no-cache-dir")
    assert not installation.automatic


def test_windows_installations_are_not_upgraded_automatically(installed: Any) -> None:
    installed(r"C:\Users\me\pipx\venvs\octoxlabs-cli", windows=True)
    assert not detect_installation(prerelease=False).automatic


@pytest.mark.parametrize(
    ("prefix", "homebrew"),
    [
        ("/opt/homebrew/Cellar/octoxlabs-cli/1.0.0/libexec", "/opt/homebrew"),
        ("/usr/local/Cellar/octoxlabs-cli/1.0.0_1/libexec", "/usr/local"),
        ("/home/linuxbrew/.linuxbrew/Cellar/octoxlabs-cli/1.0.0/libexec", "/home/linuxbrew/.linuxbrew"),
    ],
)
def test_homebrew_installation(installed: Any, prefix: str, homebrew: str) -> None:
    installed(prefix)

    installation = detect_installation(prerelease=False)

    assert installation.method is InstallMethod.HOMEBREW
    assert installation.prepare == ("brew", "update")
    assert installation.command == ("brew", "upgrade", "octoxlabs/tap/octoxlabs-cli")
    assert installation.shell_command == "brew update && brew upgrade octoxlabs/tap/octoxlabs-cli"
    assert installation.python == f"{homebrew}/opt/octoxlabs-cli/libexec/bin/python"
    assert installation.automatic


def test_homebrew_is_found_through_its_opt_link(installed: Any, tmp_path: Path) -> None:
    keg = tmp_path / "Cellar" / "octoxlabs-cli" / "1.0.0" / "libexec"
    keg.mkdir(parents=True)
    (tmp_path / "opt").mkdir()
    (tmp_path / "opt" / "octoxlabs-cli").symlink_to(keg.parent)
    installed(str(tmp_path / "opt" / "octoxlabs-cli" / "libexec"))

    assert detect_installation(prerelease=False).method is InstallMethod.HOMEBREW


def test_another_homebrew_formula_is_not_this_one(installed: Any) -> None:
    installed("/opt/homebrew/Cellar/python@3.13/3.13.5/Frameworks/Python.framework/Versions/3.13")
    assert detect_installation(prerelease=False).method is not InstallMethod.HOMEBREW


def test_source_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "_is_editable", lambda: True)

    installation = detect_installation(prerelease=False)

    assert (installation.method, installation.command, installation.automatic) == (
        InstallMethod.SOURCE,
        ("git", "pull"),
        False,
    )


@pytest.mark.parametrize(
    ("direct_url", "expected"),
    [
        ('{"url": "file:///src", "dir_info": {"editable": true}}', True),
        ('{"url": "https://pypi.org"}', False),
        (None, False),
    ],
)
def test_is_editable_reads_the_install_record(direct_url: str | None, expected: bool) -> None:
    distribution = mock.Mock(**{"read_text.return_value": direct_url})
    with mock.patch.object(metadata, "distribution", return_value=distribution):
        assert updates._is_editable() is expected


def test_is_editable_when_the_package_is_not_installed() -> None:
    with mock.patch.object(metadata, "distribution", side_effect=metadata.PackageNotFoundError):
        assert updates._is_editable() is False


# -- Latest version ----------------------------------------------------------------------------------------------


def test_latest_version_skips_prereleases_yanked_and_invalid_versions(mocked: responses.RequestsMock) -> None:
    mocked.get(
        PYPI_URL,
        json=releases(
            **{
                "0.1.0": FILE,
                "0.2.0": FILE,
                "0.3.0rc1": FILE,
                "0.4.0": [{"filename": "x.whl", "yanked": True}],
                "0.5.0": [],
                "not-a-version": FILE,
            }
        ),
    )

    assert latest_version(prerelease=False, timeout=1) == Version("0.2.0")


def test_latest_version_includes_prereleases_when_asked(mocked: responses.RequestsMock) -> None:
    mocked.get(PYPI_URL, json=releases(**{"0.1.0.dev0": FILE, "0.1.0rc1": FILE, "0.1.0": FILE, "0.2.0a1": FILE}))
    assert latest_version(prerelease=True, timeout=1) == Version("0.2.0a1")


@pytest.mark.parametrize(
    "response",
    [
        {"body": requests.ConnectionError("offline")},
        {"status": 404, "json": {"message": "Not Found"}},
        {"body": "<html>"},
        {"json": {"info": {}}},
        {"json": releases(**{"1.0.0rc1": FILE})},
    ],
)
def test_latest_version_failures(mocked: responses.RequestsMock, response: dict[str, Any]) -> None:
    mocked.get(PYPI_URL, **response)
    with pytest.raises(UpdateCheckError):
        latest_version(prerelease=False, timeout=1)


# -- Check cache -------------------------------------------------------------------------------------------------


@pytest.fixture
def check_cache(tmp_path: Path) -> CheckCache:
    return CheckCache(tmp_path / "octoxlabs" / "update-check.json")


def test_check_cache_keeps_a_check_for_a_day(check_cache: CheckCache) -> None:
    check_cache.set(Version("0.2.0"), prerelease=False, now=1000)

    assert check_cache.get(prerelease=False, now=1000 + CHECK_INTERVAL - 1) == Version("0.2.0")
    assert check_cache.get(prerelease=False, now=1000 + CHECK_INTERVAL) is None
    assert check_cache.get(prerelease=True, now=1000) is None
    assert check_cache.get(prerelease=False, now=999) is None


def test_check_cache_ignores_a_missing_or_broken_file(check_cache: CheckCache) -> None:
    assert check_cache.get(prerelease=False, now=0) is None
    check_cache.path.parent.mkdir(parents=True)
    check_cache.path.write_text('{"latest": "x"}')
    assert check_cache.get(prerelease=False, now=0) is None


def test_check_cache_failures_are_not_errors(check_cache: CheckCache) -> None:
    check_cache.path.parent.write_text("a file where the directory should be")
    check_cache.set(Version("0.2.0"), prerelease=False, now=0)


def test_check_cache_removes_its_temporary_file_when_it_cannot_replace(check_cache: CheckCache) -> None:
    with mock.patch.object(os, "replace", side_effect=OSError("read-only")):
        check_cache.set(Version("0.2.0"), prerelease=False, now=0)
    assert list(check_cache.path.parent.iterdir()) == []


def test_default_check_cache_is_in_the_cli_cache_directory(tmp_path: Path) -> None:
    path = CheckCache.default({"XDG_CACHE_HOME": str(tmp_path)}).path
    assert path == tmp_path / "octoxlabs" / "update-check.json"


# -- Notice ------------------------------------------------------------------------------------------------------


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    ("environ", "stderr", "expected"),
    [
        ({}, Terminal(), True),
        ({}, io.StringIO(), False),
        ({"CI": "true"}, Terminal(), False),
        ({"OCTOXLABS_NO_UPDATE_CHECK": "true"}, Terminal(), False),
        ({"OCTOXLABS_NO_UPDATE_CHECK": "false"}, Terminal(), True),
    ],
)
def test_notice_is_wanted_only_at_a_terminal(environ: dict[str, str], stderr: io.StringIO, expected: bool) -> None:
    assert UpdateNotice.wanted(environ, stderr) is expected


def test_notice_rejects_an_invalid_setting() -> None:
    with pytest.raises(CLIError, match="OCTOXLABS_NO_UPDATE_CHECK must be true or false"):
        UpdateNotice.wanted({"OCTOXLABS_NO_UPDATE_CHECK": "maybe"}, Terminal())


@pytest.fixture
def notice_environ(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    monkeypatch.setattr(updates, "current_version", lambda: Version("0.1.0"))
    return {"XDG_CACHE_HOME": str(tmp_path)}


def test_notice_uses_a_recent_check_without_asking_pypi(notice_environ: dict[str, str]) -> None:
    CheckCache.default(notice_environ).set(Version("0.2.0"), prerelease=False, now=time.time())
    stderr = io.StringIO()
    notice = UpdateNotice(notice_environ, stderr=stderr)

    with mock.patch.object(updates, "latest_version") as latest:
        notice.start()
        notice.finish()

    latest.assert_not_called()
    assert "A new version of octoxlabs-cli is available: 0.1.0 → 0.2.0" in stderr.getvalue()
    assert "octoxlabs upgrade" in stderr.getvalue()


def test_notice_checks_pypi_and_records_the_result(notice_environ: dict[str, str]) -> None:
    stderr = io.StringIO()
    notice = UpdateNotice(notice_environ, stderr=stderr)

    with mock.patch.object(updates, "latest_version", return_value=Version("0.3.0")):
        notice.start()
        notice.finish()

    assert "0.1.0 → 0.3.0" in stderr.getvalue()
    assert CheckCache.default(notice_environ).get(prerelease=False, now=time.time()) == Version("0.3.0")


@pytest.mark.parametrize("latest", [Version("0.1.0"), UpdateCheckError("offline")])
def test_notice_says_nothing_without_a_newer_version(
    notice_environ: dict[str, str], latest: Version | UpdateCheckError
) -> None:
    stderr = io.StringIO()
    notice = UpdateNotice(notice_environ, stderr=stderr)

    with mock.patch.object(updates, "latest_version", side_effect=[latest]):
        notice.start()
        notice.finish()

    assert stderr.getvalue() == ""


def test_notice_writes_to_the_current_standard_error(
    notice_environ: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    CheckCache.default(notice_environ).set(Version("0.2.0"), prerelease=False, now=time.time())
    notice = UpdateNotice(notice_environ)
    notice.start()
    notice.finish()
    assert "0.1.0 → 0.2.0" in capsys.readouterr().err


def test_notice_entry_in_cache_file_is_json(notice_environ: dict[str, str]) -> None:
    path = CheckCache.default(notice_environ).path
    CheckCache(path).set(Version("0.2.0"), prerelease=True, now=5)
    assert json.loads(path.read_text()) == {"latest": "0.2.0", "prerelease": True, "checked_at": 5}
