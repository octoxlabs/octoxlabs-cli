"""The query language of inventory searches, as the help of the commands that take a query explains it."""

from __future__ import annotations

from collections.abc import Collection

from rich.markup import escape

from octoxlabs_cli.query_fields import ADAPTER_SPECIFIC, fields_in, missing_fields, suggestion

TOPIC = "query-syntax"
"""The help topic that explains the query language: ``octoxlabs help query-syntax``."""

SEE_SYNTAX = f"octoxlabs help {TOPIC}"

_OPERATORS = """\
  FIELD = value             The exact value; case matters             OS.Type = Windows
  FIELD = val*              A wildcard pattern                        Hostname = web-*
  FIELD ~ text              Contains text; case does not matter       OS.Type ~ windows
  FIELD startswith text     Also endswith                             Hostname startswith web
  FIELD IN [[a, b]]         Any of the values                         Adapters IN [[aws-ec2, azure]]
  FIELD is EMPTY            Has no value; is ANY has one              Category is EMPTY
  FIELD >= value            Also >, < and <=; dates take now-7d/d     LastSeen >= now-7d/d
  FIELD RE //regex//        A regular expression                      Hostname RE //web-[0-9]+//
  {LIST[A = x;; B ~ y]}     One item of a list matches all, see below {NetworkInterfaces[InterfaceName ~ eth]}
  A AND B, A OR B, NOT A    In any case; OR binds loosest: use ( )    (A OR B) AND NOT C
  Query is ID               A saved query's conditions                Query is 68d3dcf0-d6fd
  text                      The text anywhere in a record             web-01"""


def no_match(inventory: str, query: str, known: Collection[str] | None = None) -> str:
    """What to say when a query finds nothing, given the inventory's field names when they could be read.

    A missing field is named, with the field that differs only in case; when every field exists, the values are what
    matched nothing. Fields under Specifics are not looked up, so a query on them gets neither verdict.
    """
    fields = fields_in(query)
    missing = missing_fields(query, known) if known is not None else []
    if known is not None and missing:
        names = ", ".join(
            f"{field} (did you mean {match}?)" if (match := suggestion(field, known)) else field for field in missing
        )
        what = "field" if len(missing) == 1 else "fields"
        return (
            f"No {inventory} match: the inventory has no {what} {names}. A field holds values only when an adapter "
            f"fills it. See the fields with: octoxlabs {inventory} fields, and which adapters fill one with: "
            "octoxlabs adapters list --mapping FIELD"
        )
    if any(field.split(".")[0].casefold() == ADAPTER_SPECIFIC for field in fields):
        return (
            f"No {inventory} match the query. Specifics fields hold each adapter's own data, under the names the "
            f"adapter gives them: see them in a record with: octoxlabs {inventory} search QUERY -f Specifics --limit 1"
        )
    if known is not None and fields:
        return (
            f"No {inventory} match: the fields exist, but no record holds these values. = compares the whole value "
            f"and its case; ~ finds a part of it in any case. See: {SEE_SYNTAX}"
        )
    return (
        f"No {inventory} match the query. A misspelled field, or a value in the wrong case, matches nothing rather "
        f"than failing: see {SEE_SYNTAX}, and the field names with: octoxlabs {inventory} fields"
    )


def query_syntax(inventory: str) -> str:
    """The query language, for the help of an inventory's commands that take a query."""
    note = "" if inventory == "devices" else " (the examples use device fields)"
    return f"""[bold]Query syntax[/bold]{note}

{escape(_OPERATORS)}

[bold]Nested queries[/bold]

Some fields hold a list of items, such as a device's WindowsFeatures or InstalledSoftware. Braces make every
condition, separated by ;;, hold for the same item. Windows devices with an ASP.NET feature older than 4.8.4813.0:

  {escape("{WindowsFeatures[Name ~ ASP.NET;; Version < 4.8.4813.0]}")}

Without braces, WindowsFeatures.Name ~ ASP.NET AND WindowsFeatures.Version < 4.8.4813.0 also matches a device whose
ASP.NET is current but some other feature is older. Version fields compare as versions, so 4.8.10 comes after 4.8.9.

[bold]Fields and values[/bold]

A misspelled field, or a value in the wrong case, finds no records rather than an error; when a query finds nothing,
the CLI names the fields the inventory does not have. Use ~ when unsure of the case.

A field holds values only when an adapter fills it, and some adapters fill a field only when a setting of their
connection turns it on. Specifics.ADAPTER.FIELD holds each adapter's own data under the names the adapter gives it,
such as Specifics.aws-ec2.InstanceType; see them in a record with -f Specifics.

  Field names               octoxlabs {inventory} fields
  Adapters that fill one    octoxlabs adapters list --mapping FIELD
  A connection's settings   octoxlabs connections get ID
  Saved queries             octoxlabs queries list --inventory {inventory}
"""
