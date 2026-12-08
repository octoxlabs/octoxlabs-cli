"""``octoxlabs settings users``: the accounts that sign in to the platform.

What an API token may change is narrower than what a browser session may: it creates users inactive, and it cannot
make administrators, activate users, set passwords, or change the username or email a user signs in with. The
commands offer only what a token can do; the rest is done in the web interface.
"""

from __future__ import annotations

import secrets
import string
import sys
from enum import StrEnum
from typing import Annotated, Any

import typer
from octoxlabs.models import User

from octoxlabs_cli import prompts
from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.commands.settings import lookup
from octoxlabs_cli.listing import AllOption, LimitOption, Listing, PageOption, choose_window, mention_more
from octoxlabs_cli.output import Column, Output
from octoxlabs_cli.state import get_state

ACTIVATE = "An administrator activates it in the web interface: Settings → Users."
PASSWORD_LENGTH = 20
# The server asks for a lowercase and an uppercase letter, a digit and a character of none of these.
PASSWORD_CLASSES = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!#$%&*+-=?@^_")

app = typer.Typer(
    name="users",
    help="Users who sign in to the platform: list, create, change and delete them.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

COLUMNS = (
    Column("id", "ID"),
    Column("username", "Username"),
    Column("name", "Name"),
    Column("email", "Email"),
    Column("role", "Role"),
    Column("groups", "Groups"),
    Column("is_active", "Active"),
    Column("is_ldap", "LDAP"),
    Column("last_login", "Last login"),
)


class Role(StrEnum):
    """The roles an API token can give: only a browser session makes administrators."""

    NORMAL = "normal"
    AUDITOR = "auditor"


class ListedRole(StrEnum):
    ADMIN = "admin"
    AUDITOR = "auditor"
    NORMAL = "normal"


UserArgument = Annotated[str, typer.Argument(metavar="USER", help="The user's id or username.")]
RoleOption = Annotated[
    Role | None,
    typer.Option(
        case_sensitive=False,
        show_default=False,
        help="normal: what its groups allow. auditor: read everything, change nothing.",
    ),
]
GroupsOption = Annotated[
    list[str] | None,
    typer.Option("--group", "-g", metavar="GROUP", show_default=False, help="A group to add it to, by name or id."),
]


def record(user: User) -> dict[str, Any]:
    """A user as the commands show it."""
    return {
        "id": user.id,
        "username": user.username,
        "name": " ".join(part for part in (user.first_name, user.last_name) if part),
        "email": user.email,
        "role": user.role,
        "groups": [group.name for group in user.groups],
        "is_active": user.is_active,
        "is_ldap": user.is_ldap,
        "last_login": user.last_login,
    }


@app.command(
    "list",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings users list
  octoxlabs settings users list --search jdoe
  octoxlabs settings users list --role admin --all
""",
)
def list_users(
    ctx: typer.Context,
    search: Annotated[
        str | None,
        typer.Option("--search", "-s", show_default=False, help="Only users whose username, name or email has this."),
    ] = None,
    role: Annotated[
        ListedRole | None, typer.Option(case_sensitive=False, show_default=False, help="Only users with this role.")
    ] = None,
    limit: LimitOption = None,
    page_number: PageOption = None,
    fetch_all: AllOption = False,
    output: OutputOption = None,
) -> None:
    """List users."""
    out = Output.choose(output)
    window = choose_window(limit, fetch_all, page_number)
    users = get_state(ctx).client.users
    listing = Listing(
        lambda page, size: users.list(
            search=search, role=role.value if role is not None else None, page=page, size=size
        ),
        window,
    )
    shown = out.rows((record(user) for user in listing), COLUMNS)
    mention_more(out, listing.total, shown, "users", window)


@app.command(
    "get", epilog="[bold]Examples[/bold]\n\n  octoxlabs settings users get jdoe\n  octoxlabs settings users get 7\n"
)
def get_user(ctx: typer.Context, user: UserArgument, output: OutputOption = None) -> None:
    """Show a user."""
    out = Output.choose(output)
    out.object(record(lookup.user(get_state(ctx).client, user)))


@app.command(
    "create",
    epilog=f"""[bold]Examples[/bold]

  octoxlabs settings users create jdoe --email jdoe@example.com --first-name John --last-name Doe
  octoxlabs settings users create jdoe ... --group SOC --group Auditors
  printf '%s' "$PASSWORD" | octoxlabs settings users create jdoe ... --password-stdin
  octoxlabs settings users create jdoe ... --ldap

Without --password-stdin or --ldap, the user gets a random password, shown once in the result.
The user is created inactive. {ACTIVATE}
""",
)
def create_user(
    ctx: typer.Context,
    username: Annotated[str, typer.Argument(metavar="USERNAME", help="The name the user signs in with.")],
    email: Annotated[str, typer.Option(help="The user's email address.")],
    first_name: Annotated[str, typer.Option(help="The user's first name.")],
    last_name: Annotated[str, typer.Option(help="The user's last name.")],
    role: RoleOption = None,
    groups: GroupsOption = None,
    password_stdin: Annotated[
        bool,
        typer.Option(
            "--password-stdin",
            help="Read the password from standard input; at a terminal, ask for it without showing it.",
        ),
    ] = False,
    ldap: Annotated[
        bool, typer.Option("--ldap", help="The user signs in with its directory password, through LDAP.")
    ] = False,
    output: OutputOption = None,
) -> None:
    """Create a user, inactive."""
    out = Output.choose(output)
    if ldap and password_stdin:
        raise typer.BadParameter("an LDAP user signs in with its directory password", param_hint="--password-stdin")
    if groups and role is Role.AUDITOR:
        raise typer.BadParameter("only normal users are in groups", param_hint="--group")
    password: str | None = None
    generated = False
    if password_stdin:
        password = _read_password()
    elif not ldap:
        password, generated = generate_password(), True
    client = get_state(ctx).client
    group_ids = [lookup.group(client, value, detail=False).id for value in dict.fromkeys(groups or [])]
    user = client.users.create(
        username=username,
        email=email,
        first_name=first_name,
        last_name=last_name,
        password=password,
        role=role.value if role is not None else None,
        group_ids=group_ids or None,
        is_ldap=ldap,
    )
    data = record(user)
    summary = f"Created the user {user.username} (id {user.id}), inactive. {ACTIVATE}"
    if generated:
        data["password"] = password
        summary += f"\nIts password, shown only now: {password}"
    out.object(data, summary=summary)


@app.command(
    "update",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings users update jdoe --role auditor
  octoxlabs settings users update jdoe --add-group SOC --remove-group Interns
  octoxlabs settings users update 7 --deactivate

Making a user an auditor takes it out of its groups. Usernames, emails and passwords are changed, and users
activated or made administrators, in the web interface.
""",
)
def update_user(
    ctx: typer.Context,
    user: UserArgument,
    first_name: Annotated[str | None, typer.Option(show_default=False, help="A new first name.")] = None,
    last_name: Annotated[str | None, typer.Option(show_default=False, help="A new last name.")] = None,
    role: RoleOption = None,
    add_group: Annotated[
        list[str] | None,
        typer.Option(metavar="GROUP", show_default=False, help="A group to add the user to, by name or id."),
    ] = None,
    remove_group: Annotated[
        list[str] | None,
        typer.Option(metavar="GROUP", show_default=False, help="A group to take the user out of, by name or id."),
    ] = None,
    deactivate: Annotated[
        bool, typer.Option("--deactivate", help="Stop the user from signing in, keeping the account.")
    ] = False,
    output: OutputOption = None,
) -> None:
    """Change a user. Only the options given change."""
    out = Output.choose(output)
    if not (first_name is not None or last_name is not None or role or add_group or remove_group or deactivate):
        raise typer.BadParameter(
            "give at least one of --first-name, --last-name, --role, --add-group, --remove-group or --deactivate"
        )
    if add_group and role is Role.AUDITOR:
        raise typer.BadParameter("only normal users are in groups", param_hint="--add-group")
    client = get_state(ctx).client
    current = lookup.user(client, user)
    group_ids: list[int] | None = None
    if add_group or remove_group:
        member_of = [group.id for group in current.groups]
        removed = [lookup.group(client, value, detail=False) for value in remove_group or []]
        strangers = [group.name for group in removed if group.id not in member_of]
        if strangers:
            raise typer.BadParameter(
                f"{current.username} is not in {', '.join(strangers)}", param_hint="--remove-group"
            )
        group_ids = [group_id for group_id in member_of if group_id not in {group.id for group in removed}]
        group_ids += [
            group_id
            for group_id in (lookup.group(client, value, detail=False).id for value in add_group or [])
            if group_id not in group_ids
        ]
    updated = client.users.update(
        current.id,
        username=current.username,
        first_name=first_name,
        last_name=last_name,
        role=role.value if role is not None else None,
        group_ids=group_ids,
        is_active=False if deactivate else None,
    )
    out.object(record(updated), summary=f"Updated the user {updated.username}")


@app.command(
    "delete",
    epilog="""[bold]Examples[/bold]

  octoxlabs settings users delete jdoe
  octoxlabs settings users delete jdoe asmith --yes

To keep the account but stop it from signing in: octoxlabs settings users update USER --deactivate
""",
)
def delete_users(
    ctx: typer.Context,
    users: Annotated[list[str], typer.Argument(metavar="USER", help="The users' ids or usernames.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Delete without asking first.")] = False,
    output: OutputOption = None,
) -> None:
    """Delete users."""
    out = Output.choose(output)
    client = get_state(ctx).client
    found = list({user.id: user for user in (lookup.user(client, value) for value in users)}.values())
    names = ", ".join(user.username for user in found)
    prompts.confirm(f"Delete the user{'s' if len(found) > 1 else ''} {names}?", yes=yes, action="Deleting users")
    for user in found:
        client.users.delete(user.id)
    out.object(
        {"deleted": [user.id for user in found]},
        summary=f"Deleted the user{'s' if len(found) > 1 else ''} {names}",
    )


def generate_password(length: int = PASSWORD_LENGTH) -> str:
    """A random password the server's rules accept: every character class, and long."""
    characters = [secrets.choice(characters) for characters in PASSWORD_CLASSES]
    alphabet = "".join(PASSWORD_CLASSES)
    characters += [secrets.choice(alphabet) for _ in range(length - len(characters))]
    secrets.SystemRandom().shuffle(characters)
    return "".join(characters)


def _read_password() -> str:
    if prompts.can_prompt():
        password: str = typer.prompt("Password", hide_input=True, confirmation_prompt=True, err=True)
    else:
        password = sys.stdin.read().removesuffix("\n").removesuffix("\r")
    if not password:
        raise typer.BadParameter("the password is empty", param_hint="--password-stdin")
    return password
