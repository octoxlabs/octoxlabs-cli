"""Finding the users, teams, labels, items and saved queries case commands name.

Users go by username (``me`` is the token's user), teams and labels by name, items by id or by the record they
track. A value of digits only is an id.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable, Sequence
from typing import Any, Final

from octoxlabs import UNSET, NotFoundError, OctoxLabs
from octoxlabs.models import CasePriority, CaseStatus, Inventory, Query, Team

from octoxlabs_cli.commands.settings import lookup as settings_lookup
from octoxlabs_cli.errors import CLIError, ExitCode

NONE: Final = "none"
"""The value that clears an assignee, a team or a due date."""

PRIORITIES: Final = {priority.name.lower(): priority for priority in CasePriority}
STATUSES: Final = {status.value: status for status in CaseStatus}
RECORD_FIELDS: Final = {Inventory.DEVICE: "Hostname", Inventory.VULNERABILITY: "Id"}
"""The field that holds a record's id in search results, for ids piped in as JSON Lines."""


def _record_id(value: str) -> int | None:
    return int(value) if value.isdigit() else None


def split(values: Iterable[str] | None) -> list[str]:
    """Values given repeated or separated with commas."""
    return [item.strip() for value in values or () for item in value.split(",") if item.strip()]


def nullable(value: str | None, resolve: Callable[[str], Any]) -> Any:
    """An option that can clear a value: ``UNSET`` when not given, ``None`` for ``none``, else ``resolve(value)``."""
    if value is None:
        return UNSET
    return None if value.casefold() == NONE else resolve(value)


def user_id(client: OctoxLabs, value: str) -> int:
    """The id of the user with this id or username; ``me`` is the token's user."""
    if value.casefold() == "me":
        return client.me().id
    return settings_lookup.user(client, value).id


def team(client: OctoxLabs, value: str) -> Team:
    """The team with this id or name."""
    team_id = _record_id(value)
    found: Team | None
    if team_id is not None:
        try:
            found = client.teams.get(team_id)
        except NotFoundError:
            found = None
    else:
        found = client.teams.find(value)
    if found is None:
        raise CLIError(
            f"No team has the {'id' if team_id is not None else 'name'} {value}",
            exit_code=ExitCode.NOT_FOUND,
            hint="List the teams with: octoxlabs cases teams list",
        )
    return found


def label_ids(client: OctoxLabs, values: Sequence[str]) -> list[int]:
    """The ids of the labels with these ids or names."""
    ids: list[int] = []
    for value in values:
        label_id = _record_id(value)
        if label_id is None:
            found = client.case_labels.find(value)
            if found is None:
                raise CLIError(
                    f"No label is called {value}",
                    exit_code=ExitCode.NOT_FOUND,
                    hint=f"Create it with: octoxlabs cases labels create {value}",
                )
            label_id = found.id
        ids.append(label_id)
    return list(dict.fromkeys(ids))


def saved_query(client: OctoxLabs, query_id: str) -> Query:
    """A saved query that cases can be opened from: one of the device or vulnerability inventory."""
    try:
        query = client.queries.get(query_id)
    except NotFoundError:
        raise CLIError(
            f"No saved query has the id {query_id}",
            exit_code=ExitCode.NOT_FOUND,
            hint="List them with: octoxlabs queries list -i devices",
        ) from None
    if query.inventory not in RECORD_FIELDS:
        raise CLIError(
            f"The saved query {query.name} is not of the device or vulnerability inventory",
            exit_code=ExitCode.USAGE,
            hint="Cases track devices or vulnerabilities.",
        )
    return query


def record_ids(values: Sequence[str], inventory: Inventory) -> list[str]:
    """Record ids from the command line; ``-`` reads them from standard input.

    Standard input holds an id per line, or JSON Lines as ``octoxlabs devices search -o jsonl`` writes them, whose
    ``Hostname`` (devices) or ``Id`` (vulnerabilities) is the id.
    """
    ids: list[str] = []
    for value in values:
        if value.strip() == "-":
            ids.extend(_ids_from_lines(sys.stdin.read().splitlines(), inventory))
        else:
            ids.extend(split([value]))
    if not ids:
        raise CLIError("No records were given", exit_code=ExitCode.USAGE)
    return list(dict.fromkeys(ids))


def _ids_from_lines(lines: Iterable[str], inventory: Inventory) -> list[str]:
    field = RECORD_FIELDS[inventory]
    ids: list[str] = []
    for line in (line.strip() for line in lines):
        if not line.startswith("{"):
            if line:
                ids.append(line)
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            raise CLIError(
                f"A line of standard input is not valid JSON: {line[:80]}", exit_code=ExitCode.USAGE
            ) from None
        value = record.get(field) if isinstance(record, dict) else None
        if not isinstance(value, str) or not value:
            raise CLIError(
                f"A record on standard input has no {field}",
                exit_code=ExitCode.USAGE,
                hint=f"Search with the field, as in: -f {field} -o jsonl",
            )
        ids.append(value)
    return ids


def item_ids(client: OctoxLabs, case: str, values: Sequence[str]) -> list[int]:
    """Item ids from ids, or from the records the items track: a hostname, or a vulnerability of the case."""
    ids: list[int] = []
    for value in split(values):
        item_id = _record_id(value)
        if item_id is not None:
            ids.append(item_id)
            continue
        matching = [
            item.id
            for item in client.cases.iter_items(case, search=value)
            if value in (item.primary_key, item.source_key)
        ]
        if not matching:
            raise CLIError(
                f"No item of {case} tracks {value}",
                exit_code=ExitCode.NOT_FOUND,
                hint=f"List the items with: octoxlabs cases items list {case}",
            )
        ids.extend(matching)
    return list(dict.fromkeys(ids))
