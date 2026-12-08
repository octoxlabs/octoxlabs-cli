"""Finding the users, groups, permissions and adapters that settings commands name.

People and agents name records the way the web interface shows them: users by username, groups by name, adapters by
slug and permissions by codename. A value of digits only is an id.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import TypeVar

from octoxlabs import NotFoundError, OctoxLabs
from octoxlabs.models import Adapter, Group, Permission, User

from octoxlabs_cli.errors import CLIError, ExitCode

T = TypeVar("T")


def _record_id(value: str) -> int | None:
    return int(value) if value.isdigit() else None


def user(client: OctoxLabs, value: str) -> User:
    """The user with this id or username."""
    user_id = _record_id(value)
    found = _unless_missing(client.users.get, user_id) if user_id is not None else client.users.find(value)
    if found is None:
        raise CLIError(
            f"No user has the {'id' if user_id is not None else 'username'} {value}",
            exit_code=ExitCode.NOT_FOUND,
            hint=f"Find users with: octoxlabs settings users list --search {value}",
        )
    return found


def group(client: OctoxLabs, value: str, *, detail: bool = True) -> Group:
    """The group with this id or name; with its members, adapters and permissions unless ``detail`` is false."""
    group_id = _record_id(value)
    found: Group | None = None
    if group_id is None:
        found = client.groups.find(value)
        group_id = found.id if found is not None and detail else None
    if group_id is not None:
        found = _unless_missing(client.groups.get, group_id)
    if found is None:
        raise CLIError(
            f"No group has the {'id' if value.isdigit() else 'name'} {value}",
            exit_code=ExitCode.NOT_FOUND,
            hint="List the groups with: octoxlabs settings groups list",
        )
    return found


def adapter(client: OctoxLabs, value: str) -> Adapter:
    """The adapter with this id, slug or name."""
    adapter_id = _record_id(value)
    if adapter_id is not None:
        found = _unless_missing(client.adapters.get, adapter_id)
    else:
        wanted = value.casefold()
        found = next(
            (
                item
                for item in client.adapters.iter(search=value)
                if wanted in (item.slug.casefold(), item.name.casefold())
            ),
            None,
        )
    if found is None:
        raise CLIError(
            f"No adapter has the {'id' if adapter_id is not None else 'slug or name'} {value}",
            exit_code=ExitCode.NOT_FOUND,
            hint="Adapter slugs look like active-directory; a group's adapters are listed by: "
            "octoxlabs settings groups get GROUP",
        )
    return found


def permission_name(permission: Permission) -> str:
    """How commands name a permission: its app and codename, such as ``devices.view_device``."""
    return f"{permission.app}.{permission.codename}" if permission.app else permission.codename


class Permissions:
    """The permissions groups can be granted, fetched once and looked up by name."""

    def __init__(self, permissions: Iterable[Permission]) -> None:
        self._all = list(permissions)

    @classmethod
    def fetch(cls, client: OctoxLabs) -> Permissions:
        return cls(client.permissions.iter())

    def ids(self, values: Sequence[str]) -> list[int]:
        """The ids of the permissions named ``app.codename``, or by codename alone when only one app has it."""
        return [self._find(value).id for value in values]

    def _find(self, value: str) -> Permission:
        matches = [
            permission
            for permission in self._all
            if value in (permission_name(permission), permission.codename) or value == str(permission.id)
        ]
        exact = [permission for permission in matches if permission_name(permission) == value]
        if len(exact) == 1:
            return exact[0]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise CLIError(
                f"More than one permission is called {value}: "
                + ", ".join(permission_name(permission) for permission in matches),
                exit_code=ExitCode.USAGE,
                hint="Name it with its app, such as " + permission_name(matches[0]),
            )
        raise CLIError(
            f"No permission is called {value}",
            exit_code=ExitCode.NOT_FOUND,
            hint=f"Find permissions with: octoxlabs settings permissions list --search {value.rpartition('.')[2]}",
        )


def _unless_missing(get: Callable[[int], T], record_id: int) -> T | None:
    try:
        return get(record_id)
    except NotFoundError:
        return None
