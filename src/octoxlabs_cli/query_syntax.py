"""The query language of inventory searches, as the help of the commands that take a query explains it."""

from __future__ import annotations

from rich.markup import escape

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


def no_match(inventory: str) -> str:
    """What to say when a query finds nothing: often a misspelled field or a value in the wrong case."""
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

A misspelled field, or a value in the wrong case, finds no records rather than an error.
Use ~ when unsure of the case.

  Field names     octoxlabs {inventory} fields
  Saved queries   octoxlabs queries list --inventory {inventory}
"""
