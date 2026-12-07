from __future__ import annotations

import json
import logging
import os
import stat
import time
from pathlib import Path

import pytest

from octoxlabs_cli import token_cache
from octoxlabs_cli.token_cache import FileTokenCache, default_directory

KEY = "a" * 64
OTHER_KEY = "b" * 64

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions")


@pytest.fixture
def cache(tmp_path: Path) -> FileTokenCache:
    return FileTokenCache(tmp_path / "tokens")


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def write(path: Path, content: str, file_mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(file_mode)


def test_stores_and_returns_a_token(cache: FileTokenCache) -> None:
    cache.set(KEY, "access", time.time() + 900)
    assert cache.get(KEY) == "access"
    assert cache.get(OTHER_KEY) is None


def test_file_content(cache: FileTokenCache) -> None:
    cache.set(KEY, "access", 1234567890.5)
    assert json.loads((cache.directory / f"{KEY}.json").read_text()) == {
        "access_token": "access",
        "expires_at": 1234567890.5,
    }


@posix_only
def test_files_and_directory_are_private(cache: FileTokenCache) -> None:
    cache.set(KEY, "access", None)
    assert mode(cache.directory) == 0o700
    assert mode(cache.directory / f"{KEY}.json") == 0o600


@posix_only
def test_an_open_directory_is_made_private(cache: FileTokenCache) -> None:
    cache.directory.mkdir(mode=0o755)
    cache.directory.chmod(0o755)
    cache.set(KEY, "access", None)
    assert mode(cache.directory) == 0o700


def test_a_token_without_expiry_is_kept(cache: FileTokenCache) -> None:
    cache.set(KEY, "access", None)
    assert cache.get(KEY) == "access"


def test_an_expired_token_is_deleted(cache: FileTokenCache) -> None:
    write(cache.directory / f"{KEY}.json", json.dumps({"access_token": "access", "expires_at": time.time() - 1}))
    assert cache.get(KEY) is None
    assert not (cache.directory / f"{KEY}.json").exists()


def test_delete(cache: FileTokenCache) -> None:
    cache.set(KEY, "access", None)
    cache.delete(KEY)
    assert cache.get(KEY) is None
    cache.delete(KEY)  # deleting a missing token is fine


@pytest.mark.parametrize(
    "content",
    ["not json", "[1, 2]", "{}", '{"access_token": ""}', '{"access_token": 42}'],
)
def test_unusable_files_are_ignored(cache: FileTokenCache, content: str) -> None:
    write(cache.directory / f"{KEY}.json", content)
    assert cache.get(KEY) is None


@posix_only
def test_a_file_others_can_read_is_ignored(cache: FileTokenCache, caplog: pytest.LogCaptureFixture) -> None:
    write(cache.directory / f"{KEY}.json", json.dumps({"access_token": "access"}), file_mode=0o644)
    with caplog.at_level(logging.WARNING, logger="octoxlabs_cli"):
        assert cache.get(KEY) is None
    assert "only you can read" in caplog.text


def test_something_other_than_a_file_is_ignored(cache: FileTokenCache, caplog: pytest.LogCaptureFixture) -> None:
    (cache.directory / f"{KEY}.json").mkdir(parents=True)
    with caplog.at_level(logging.WARNING, logger="octoxlabs_cli"):
        assert cache.get(KEY) is None
    assert "Ignoring" in caplog.text


@posix_only
def test_a_symbolic_link_is_not_followed(cache: FileTokenCache, tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.json"
    write(target, json.dumps({"access_token": "access"}))
    cache.directory.mkdir()
    (cache.directory / f"{KEY}.json").symlink_to(target)
    with pytest.raises(OSError):  # noqa: PT011 - the errno differs between platforms
        cache.get(KEY)


def test_permissions_are_not_checked_off_posix(cache: FileTokenCache, monkeypatch: pytest.MonkeyPatch) -> None:
    write(cache.directory / f"{KEY}.json", json.dumps({"access_token": "access"}), file_mode=0o644)
    monkeypatch.setattr(token_cache, "_POSIX", False)
    assert cache.get(KEY) == "access"


def test_storing_removes_expired_and_unusable_files(cache: FileTokenCache) -> None:
    expired = cache.directory / f"{'c' * 64}.json"
    broken = cache.directory / f"{'d' * 64}.json"
    valid = cache.directory / f"{OTHER_KEY}.json"
    write(expired, json.dumps({"access_token": "old", "expires_at": time.time() - 1}))
    write(broken, "not json")
    write(valid, json.dumps({"access_token": "current", "expires_at": time.time() + 900}))

    cache.set(KEY, "access", time.time() + 900)

    assert not expired.exists()
    assert not broken.exists()
    assert valid.exists()
    assert cache.get(KEY) == "access"


def test_a_failed_write_leaves_no_temporary_file(cache: FileTokenCache, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        cache.set(KEY, "access", None)
    assert list(cache.directory.iterdir()) == []


@pytest.mark.parametrize("key", ["", "A" * 64, "a" * 63, "../" + "a" * 61, "g" * 64])
def test_keys_must_be_sha256_hex_digests(cache: FileTokenCache, key: str) -> None:
    with pytest.raises(ValueError, match="64 lowercase hexadecimal"):
        cache.get(key)


def test_default_directory_follows_xdg(tmp_path: Path) -> None:
    assert default_directory({"XDG_CACHE_HOME": str(tmp_path)}) == tmp_path / "octoxlabs" / "tokens"


@pytest.mark.parametrize("xdg_cache_home", ["", "relative/path"])
def test_default_directory_falls_back_to_the_home_cache(xdg_cache_home: str) -> None:
    expected = Path.home() / ".cache" / "octoxlabs" / "tokens"
    assert default_directory({"XDG_CACHE_HOME": xdg_cache_home}) == expected


def test_default_directory_reads_the_process_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert default_directory() == tmp_path / "octoxlabs" / "tokens"


def test_default_directory_on_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(token_cache, "_WINDOWS", True)
    assert default_directory({"LOCALAPPDATA": str(tmp_path)}) == tmp_path / "octoxlabs" / "cache" / "tokens"
    assert default_directory({}) == Path.home() / "AppData" / "Local" / "octoxlabs" / "cache" / "tokens"


def test_a_failing_status_check_closes_the_file(cache: FileTokenCache, monkeypatch: pytest.MonkeyPatch) -> None:
    write(cache.directory / f"{KEY}.json", json.dumps({"access_token": "access"}))
    closed: list[int] = []
    real_close = os.close

    def private(status: os.stat_result) -> bool:
        raise OSError("stat failed")

    def close(descriptor: int) -> None:
        closed.append(descriptor)
        real_close(descriptor)

    monkeypatch.setattr(token_cache, "_private", private)
    monkeypatch.setattr(os, "close", close)
    with pytest.raises(OSError, match="stat failed"):
        cache.get(KEY)
    monkeypatch.undo()
    assert len(closed) == 1
