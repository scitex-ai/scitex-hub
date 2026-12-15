#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``account whoami`` — polysemous-leaf identity check.

Per scitex-dev's convention doctrine (msg 548d1e6e), ``whoami`` uses
the polysemous-leaf escape from ``_skills/general/03_interface/02_cli/
02_subcommand-structure-noun-verb.md`` §"polysemous show-me-X".
"""

from __future__ import annotations

import json
import sys

import click

from ._group import account, console
from ._token import _resolve_server


@account.command("whoami")
@click.option(
    "--server",
    "-s",
    envvar="SCITEX_HUB_URL",
    default=None,
    help="SciTeX Hub server URL (default: config hub.url or https://scitex.ai).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
def whoami(server, as_json):
    """Print who your key authenticates as (username, email, plan, key).

    Reads the v1 `hub.users.me` answer (GET /api/v1/hub/users/me) with the
    key from $SCITEX_HUB_TOKEN, the cached login token, or $SCITEX_API_KEY.

    \b
    Example:
        scitex-hub account whoami
        scitex-hub account whoami --json
        scitex-hub account whoami --server https://scitex.ai
    """
    from scitex_hub._v1 import HubApiError
    from scitex_hub.account.whoami import whoami as _whoami

    server_url = _resolve_server(server)
    try:
        data = _whoami(server=server_url)
    except HubApiError as exc:
        if as_json:
            click.echo(json.dumps(exc.as_dict(), indent=2))
        else:
            console.print(f"[red]Error:[/red] {exc}")
        sys.exit(1)

    if as_json:
        click.echo(json.dumps(data, indent=2, default=str))
        return
    credential = data.get("credential") or {}
    console.print(f"username: [cyan]{data.get('username', '?')}[/cyan]")
    console.print(f"email:    [cyan]{data.get('email') or '(not set)'}[/cyan]")
    console.print(f"id:       [cyan]{data.get('id', '?')}[/cyan]")
    console.print(f"plan:     [cyan]{data.get('plan') or '(none)'}[/cyan]")
    if credential.get("token_id"):
        expires = credential.get("expires_at") or "never"
        console.print(
            f"key:      [cyan]{credential['token_id']} (expires {expires})[/cyan]"
        )
    if credential.get("scopes"):
        console.print(f"scopes:   [cyan]{' '.join(credential['scopes'])}[/cyan]")
    console.print(f"server:   [cyan]{server_url}[/cyan]")


# EOF
