"""The query language of inventory searches, as the help of the commands that take a query explains it."""

from __future__ import annotations

from rich.markup import escape

_OPERATORS = """\
  FIELD = value             The exact value; case matters             OS.Type = Windows
  FIELD = val*              A wildcard pattern                        Hostname = web-*
  FIELD ~ text              Contains text; case does not matter       OS.Type ~ windows
  FIELD startswith text     Also endswith                             Hostname startswith web
  FIELD IN [[a, b]]         Any of the values                         Adapters IN [[aws-ec2, azure]]
  FIELD is EMPTY            Has no value; is ANY has one              Category is EMPTY
  FIELD >= value            Also >, < and <=; dates take now-7d/d     LastSeen >= now-7d/d
  FIELD RE //regex//        A regular expression                      Hostname RE //web-[0-9]+//
  {LIST[A = x;; B ~ y]}     One item of a list matches every one      {NetworkInterfaces[InterfaceName ~ eth]}
  A AND B, A OR B, NOT A    In any case; OR binds loosest: use ( )    (A OR B) AND NOT C
  Query is ID               A saved query's conditions                Query is 68d3dcf0-d6fd
  text                      The text anywhere in a record             web-01"""


def query_syntax(inventory: str) -> str:
    """The query language, for the help of an inventory's commands that take a query."""
    note = "" if inventory == "devices" else " (the examples use device fields)"
    return f"""[bold]Query syntax[/bold]{note}

{escape(_OPERATORS)}

A misspelled field, or a value in the wrong case, finds no records rather than an error.
Use ~ when unsure of the case.

  Field names     octoxlabs {inventory} fields
  Saved queries   octoxlabs queries list --inventory {inventory}
"""
