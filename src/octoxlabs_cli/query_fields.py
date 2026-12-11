"""The field names a query compares, to tell a query that names a missing field from one that matches nothing.

The server finds no records, rather than failing, for a query whose field does not exist. When a query finds nothing,
the CLI reads the fields it names here and looks them up in the inventory's fields. This reads only ``FIELD operator``
at the start of a condition, so free text and values are never taken for field names; a query it cannot read yields
fewer names, never wrong ones.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

ADAPTER_SPECIFIC = "specifics"
"""Fields under ``Specifics`` hold each adapter's raw data; the field list need not name them all."""

_REGEX = re.compile(r"\bRE\s+//.+?//")
_NESTED = re.compile(r"\{([\w@./-]+)\[(.*?)\]\}")
_JOINS = re.compile(r"\s+(?:AND|OR)\s+|[()]", re.IGNORECASE)
_LEADING_WORDS = re.compile(r"^(?:(?:AND|OR|NOT)\s+)+", re.IGNORECASE)
_FIELD = re.compile(
    r"^(?P<field>[A-Za-z_@][\w@./-]*?)\s*(?:<=|>=|=|~|<|>)"
    r"|^(?P<named>[A-Za-z_@][\w@./-]*)\s+(?:startswith|endswith|in|is|re|last|lastm|next|nextm)\b",
    re.IGNORECASE,
)
_SAVED_QUERY = re.compile(r"^Query\s+is\s", re.IGNORECASE)


def fields_in(query: str) -> list[str]:
    """The fields a query compares, in order and each once; nested conditions as ``List.Field``."""
    text = _REGEX.sub("RE //x//", query)
    found: list[str] = []
    for match in _NESTED.finditer(text):
        found += [f"{match[1]}.{name}" for part in match[2].split(";;") if (name := _field_of(part))]
    text = _NESTED.sub(" ", text)
    found += [name for clause in _JOINS.split(text) if (name := _field_of(clause))]
    return list(dict.fromkeys(found))


def _field_of(clause: str) -> str | None:
    clause = _LEADING_WORDS.sub("", clause.strip()).strip()
    if not clause or _SAVED_QUERY.match(clause):
        return None
    match = _FIELD.match(clause)
    return (match["field"] or match["named"]) if match else None


def missing_fields(query: str, known: Iterable[str]) -> list[str]:
    """The fields a query compares that the inventory does not have; ``Specifics`` fields are never counted.

    A field counts as there when the inventory has it, or fields within it (``OS`` for ``OS.Type``).
    """
    names = set(known)
    return [
        field
        for field in fields_in(query)
        if field.split(".")[0].casefold() != ADAPTER_SPECIFIC
        and field not in names
        and not any(name.startswith(f"{field}.") for name in names)
    ]


def suggestion(field: str, known: Iterable[str]) -> str | None:
    """The inventory's field that differs from ``field`` only in case, if there is one."""
    wanted = field.casefold()
    return next((name for name in known if name.casefold() == wanted), None)
