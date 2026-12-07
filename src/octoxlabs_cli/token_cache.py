"""Keep access tokens on disk, so that commands do not exchange the API token on every run.

The server limits how often an API token can be exchanged for an access token, and every command is a new process.
The SDK asks this cache first, stores the access tokens it obtains, and deletes the ones the server refuses.

Each instance and API token pair has one file, named after the key the SDK derives from the URL and a hash of the
token: neither can be read from the name. A file holds only a short-lived access token and its expiry, never the
API token. Files are readable by their owner only, and a file that others can read is ignored.
"""

from __future__ import annotations

import json
import logging
import os
import re
import stat
import tempfile
import time
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_KEY = re.compile(r"[0-9a-f]{64}")
_POSIX = os.name == "posix"
_WINDOWS = os.name == "nt"


def cache_directory(environ: Mapping[str, str] | None = None) -> Path:
    """The CLI's cache directory, inside the user's cache directory as the platform defines it."""
    env = os.environ if environ is None else environ
    if _WINDOWS:
        base = Path(env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "octoxlabs" / "cache"
    xdg_cache = env.get("XDG_CACHE_HOME", "")
    base = Path(xdg_cache) if os.path.isabs(xdg_cache) else Path.home() / ".cache"
    return base / "octoxlabs"


def default_directory(environ: Mapping[str, str] | None = None) -> Path:
    """The directory of the token files."""
    return cache_directory(environ) / "tokens"


class FileTokenCache:
    """A :class:`octoxlabs.TokenCache` that keeps one JSON file per key in a private directory."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def get(self, key: str) -> str | None:
        """The access token stored under ``key``, unless it is missing, expired or readable by others."""
        data = self._read(self._path(key))
        if data is None:
            return None
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            return None
        if _expired(data):
            self.delete(key)
            return None
        return token

    def set(self, key: str, access_token: str, expires_at: float | None) -> None:
        """Store an access token, replacing the file atomically, and remove the files of expired tokens."""
        path = self._path(key)
        self._make_directory()
        payload = json.dumps({"access_token": access_token, "expires_at": expires_at})
        # mkstemp creates the file readable by its owner only.
        descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=".", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(payload)
            os.replace(temporary, path)
        except BaseException:
            with suppress(FileNotFoundError):
                os.unlink(temporary)
            raise
        self._remove_expired(keep=path)

    def delete(self, key: str) -> None:
        """Remove the access token stored under ``key``."""
        self._path(key).unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError("A token cache key is 64 lowercase hexadecimal characters")
        return self.directory / f"{key}.json"

    def _make_directory(self) -> None:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if _POSIX and stat.S_IMODE(self.directory.stat().st_mode) != 0o700:
            self.directory.chmod(0o700)

    def _read(self, path: Path) -> dict[str, Any] | None:
        try:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return None
        try:
            private = _private(os.fstat(descriptor))
        except BaseException:
            os.close(descriptor)
            raise
        if not private:
            os.close(descriptor)
            logger.warning("Ignoring %s: it is not a file of yours that only you can read", path)
            return None
        with os.fdopen(descriptor, encoding="utf-8") as file:
            try:
                data = json.load(file)
            except ValueError:
                return None
        return data if isinstance(data, dict) else None

    def _remove_expired(self, *, keep: Path) -> None:
        for path in self.directory.glob("*.json"):
            if path == keep:
                continue
            data = self._read(path)
            if data is None or _expired(data):
                path.unlink(missing_ok=True)


def _expired(data: Mapping[str, Any]) -> bool:
    expires_at = data.get("expires_at")
    return isinstance(expires_at, int | float) and expires_at <= time.time()


def _private(status: os.stat_result) -> bool:
    if not stat.S_ISREG(status.st_mode):
        return False
    if not _POSIX:
        return True
    return status.st_uid == os.getuid() and not stat.S_IMODE(status.st_mode) & 0o077
