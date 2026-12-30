"""Find new versions of the CLI on PyPI, and the command that upgrades it the way it was installed.

The CLI is a Python package, so how to upgrade it depends on how it was installed: Homebrew, pipx, uv, a virtual
environment or a source checkout each need a different command, and some installations must not be changed by the CLI
itself.
"""

from __future__ import annotations

import json
import logging
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from importlib import metadata
from pathlib import Path
from typing import Any, Final, TextIO

import requests
from packaging.version import InvalidVersion, Version

from octoxlabs_cli._version import __version__
from octoxlabs_cli.env import ENV_NO_UPDATE_CHECK
from octoxlabs_cli.settings import env_flag
from octoxlabs_cli.state import USER_AGENT
from octoxlabs_cli.token_cache import cache_directory

logger = logging.getLogger(__name__)

PACKAGE: Final = "octoxlabs-cli"
PYPI_URL: Final = f"https://pypi.org/pypi/{PACKAGE}/json"
HOMEBREW_FORMULA: Final = f"octoxlabs/tap/{PACKAGE}"
"""The formula's full name: Homebrew 7 loads a formula of a tap it does not trust only when given its full name."""
CHECK_INTERVAL: Final = 24 * 60 * 60
"""Seconds between two checks for the notice."""
NOTICE_WAIT: Final = 1.0
"""Seconds a command may wait at its end for the notice's check to finish."""

_WINDOWS = os.name == "nt"


class UpdateCheckError(Exception):
    """PyPI could not be asked for the latest version, or its answer could not be read."""


class InstallMethod(StrEnum):
    HOMEBREW = "homebrew"
    PIPX = "pipx"
    UV = "uv"
    VIRTUALENV = "virtualenv"
    SOURCE = "source"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class Installation:
    """How the CLI was installed, and how to upgrade it."""

    method: InstallMethod
    command: tuple[str, ...]
    """The command that upgrades this installation."""
    automatic: bool
    """Whether ``octoxlabs upgrade`` may run the command itself, rather than only show it."""
    prepare: tuple[str, ...] | None = None
    """A command to run before :attr:`command`, as Homebrew's ``brew update``."""
    python: str | None = None
    """The Python of the upgraded installation, when it is not the running one."""

    @property
    def shell_command(self) -> str:
        """The commands as a person would type them."""
        steps = (self.prepare, self.command) if self.prepare else (self.command,)
        return " && ".join(shlex.join(step) for step in steps)


def current_version() -> Version:
    return Version(__version__)


def detect_installation(*, prerelease: bool) -> Installation:
    """Work out how the running CLI was installed. ``prerelease`` lets the command pick pre-release versions."""
    if _is_editable():
        return Installation(method=InstallMethod.SOURCE, command=("git", "pull"), automatic=False)

    prefix = Path(sys.prefix)
    homebrew = _homebrew_prefix(prefix)
    if homebrew is not None:
        # brew refreshes its formulae only once a day by itself: 'brew update' first finds a release made since.
        # The upgrade removes the running version's folder, so the new version is read through Homebrew's opt link.
        return Installation(
            method=InstallMethod.HOMEBREW,
            prepare=("brew", "update"),
            command=("brew", "upgrade", HOMEBREW_FORMULA),
            automatic=True,
            python=str(homebrew / "opt" / PACKAGE / "libexec" / "bin" / "python"),
        )
    # pip keeps the package index in its HTTP cache, and can serve a copy older than a release for a while: an
    # upgrade right after a release would then stay on the old version. --no-cache-dir reads the index afresh.
    pip_options = ("--pre", "--no-cache-dir") if prerelease else ("--no-cache-dir",)
    # Windows keeps the running octoxlabs.exe locked, so an upgrade could not replace it.
    automatic = not _WINDOWS
    if prefix.name == PACKAGE and prefix.parent.name == "venvs":  # $PIPX_HOME/venvs/octoxlabs-cli
        command: tuple[str, ...] = ("pipx", "upgrade", PACKAGE, f"--pip-args={' '.join(pip_options)}")
        return Installation(method=InstallMethod.PIPX, command=command, automatic=automatic)
    if prefix.name == PACKAGE and prefix.parent.name == "tools" and "uv" in prefix.parts:  # uv/tools/octoxlabs-cli
        command = ("uv", "tool", "upgrade", PACKAGE, *(("--prerelease", "allow") if prerelease else ()))
        return Installation(method=InstallMethod.UV, command=command, automatic=automatic)

    pip = (sys.executable, "-m", "pip", "install", "--upgrade", PACKAGE, *pip_options)
    if sys.prefix != sys.base_prefix:
        return Installation(method=InstallMethod.VIRTUALENV, command=pip, automatic=automatic)
    # The system's or the user's Python: changing it could break packages the operating system relies on.
    return Installation(method=InstallMethod.OTHER, command=pip, automatic=False)


def _homebrew_prefix(prefix: Path) -> Path | None:
    """Homebrew's prefix, when the CLI runs from its formula: ``<prefix>/Cellar/octoxlabs-cli/<version>/libexec``."""
    # Through Homebrew's opt link the path names no Cellar until it is resolved.
    for path in (prefix, prefix.resolve()):
        parts = path.parts
        for index in range(len(parts) - 2):
            if parts[index] == "Cellar" and parts[index + 1] == PACKAGE:
                return Path(*parts[:index])
    return None


def _is_editable() -> bool:
    with suppress(metadata.PackageNotFoundError, ValueError):
        direct_url = metadata.distribution(PACKAGE).read_text("direct_url.json")
        if direct_url:
            return bool(json.loads(direct_url).get("dir_info", {}).get("editable"))
    return False


def latest_version(*, prerelease: bool, timeout: float) -> Version:
    """The newest version on PyPI that is not yanked; pre-releases only when ``prerelease`` is set.

    Raises:
        UpdateCheckError: PyPI could not be reached, or did not list a usable version.
    """
    try:
        response = requests.get(
            PYPI_URL, timeout=timeout, headers={"Accept": "application/json", "User-Agent": USER_AGENT}
        )
        response.raise_for_status()
        releases = response.json()["releases"]
    except requests.RequestException as error:
        raise UpdateCheckError(str(error)) from error
    except (ValueError, KeyError, TypeError) as error:
        raise UpdateCheckError("PyPI answered with an unexpected document") from error

    versions = [
        version
        for text, files in releases.items()
        if (version := _version(text)) is not None
        and (prerelease or not version.is_prerelease)
        and isinstance(files, list)
        and any(not (isinstance(file, dict) and file.get("yanked")) for file in files)
    ]
    if not versions:
        raise UpdateCheckError(f"PyPI lists no release of {PACKAGE}")
    return max(versions)


def installed_version(python: str | None = None) -> Version | None:
    """The version installed now for ``python``, by default this one, or ``None`` if it cannot be read.

    It is read by a new process: the running one still has the version it started with.
    """
    script = f"import importlib.metadata as m; print(m.version({PACKAGE!r}))"
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv
            [python or sys.executable, "-c", script], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return _version(completed.stdout.strip()) if completed.returncode == 0 else None


def _version(text: Any) -> Version | None:
    try:
        return Version(text)
    except (InvalidVersion, TypeError):
        return None


@dataclass(frozen=True, slots=True)
class CheckCache:
    """The result of the last check, kept so that the notice asks PyPI at most once a day."""

    path: Path

    @classmethod
    def default(cls, environ: Mapping[str, str]) -> CheckCache:
        return cls(cache_directory(environ) / "update-check.json")

    def get(self, *, prerelease: bool, now: float) -> Version | None:
        """The version found by a check of the same kind made less than a day ago."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data["prerelease"] is prerelease and 0 <= now - float(data["checked_at"]) < CHECK_INTERVAL:
                return Version(data["latest"])
        except (OSError, ValueError, KeyError, TypeError, InvalidVersion):
            pass
        return None

    def set(self, latest: Version, *, prerelease: bool, now: float) -> None:
        """Record a check. Failing to is not an error: the next run checks again."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".update-check-", suffix=".tmp")
        except OSError as error:
            logger.debug("Could not record the update check: %s", error)
            return
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump({"latest": str(latest), "prerelease": prerelease, "checked_at": now}, file)
            os.replace(temp, self.path)
        except OSError as error:
            logger.debug("Could not record the update check: %s", error)
            with suppress(OSError):
                os.unlink(temp)


class UpdateNotice:
    """Looks for a new version while a command runs, and mentions it on standard error when the command ends.

    PyPI is asked at most once a day, in the background, and the command waits for the answer at most
    :data:`NOTICE_WAIT` seconds. The notice is meant for people: it is shown only when standard error is a terminal,
    never in CI, and never when ``OCTOXLABS_NO_UPDATE_CHECK`` is set.
    """

    def __init__(self, environ: Mapping[str, str], *, stderr: TextIO | None = None) -> None:
        self._stderr = stderr
        self._cache = CheckCache.default(environ)
        self._current = current_version()
        self._latest: Version | None = None
        self._thread: threading.Thread | None = None

    @staticmethod
    def wanted(environ: Mapping[str, str], stderr: TextIO) -> bool:
        if env_flag(environ, ENV_NO_UPDATE_CHECK, default=False) or environ.get("CI"):
            return False
        return stderr.isatty()

    def start(self) -> None:
        prerelease = self._current.is_prerelease
        self._latest = self._cache.get(prerelease=prerelease, now=time.time())
        if self._latest is None:
            self._thread = threading.Thread(target=self._check, name="octoxlabs-update-check", daemon=True)
            self._thread.start()

    def finish(self) -> None:
        if self._thread is not None:
            self._thread.join(NOTICE_WAIT)
        latest = self._latest
        if latest is not None and latest > self._current:
            stderr = self._stderr or sys.stderr
            stderr.write(
                f"\nA new version of {PACKAGE} is available: {self._current} → {latest}\n"
                "Run 'octoxlabs upgrade' to upgrade.\n"
            )

    def _check(self) -> None:
        prerelease = self._current.is_prerelease
        try:
            latest = latest_version(prerelease=prerelease, timeout=NOTICE_WAIT * 2)
        except UpdateCheckError as error:
            logger.debug("Could not check for a new version: %s", error)
            return
        self._cache.set(latest, prerelease=prerelease, now=time.time())
        self._latest = latest
