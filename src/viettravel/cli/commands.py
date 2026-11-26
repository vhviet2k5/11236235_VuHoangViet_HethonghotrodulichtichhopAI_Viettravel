"""Slash-command handling for the CLI REPL (kept out of main for clarity)."""

from __future__ import annotations

from typing import Any

from rich.console import Console

from viettravel.session.manager import LocalSessionManager


def handle_command(
    raw: str,
    console: Console,
    sessions: LocalSessionManager,
    on_help: Any,
    on_lang: Any,
) -> bool:
    """Execute a slash command. Always returns True (caller just continues)."""
    from viettravel.i18n.translate import t

    parts = raw.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/help", "/?"):
        on_help()
    elif cmd == "/plans":
        _print_plans_inline(console, sessions)
    elif cmd == "/plan" and arg:
        _print_plan_inline(console, sessions, arg)
    elif cmd == "/sessions":
        rows = sessions.list_chat_sessions()
        if not rows:
            console.print("No saved sessions yet.", style="yellow")
        else:
            console.print("[bold]Sessions[/] [dim](resume with: viettravel --resume <id>)[/]")
            for r in rows[:10]:
                console.print(f"  {r['id']}  {r['messages']} messages")
    elif cmd == "/lang":
        if arg in ("en", "vi"):
            on_lang(arg)
        else:
            console.print("Usage: /lang <en|vi>")
    else:
        console.print(t("app.help"))
    return True


def _print_plans_inline(console: Console, sessions: LocalSessionManager) -> None:
    from viettravel.cli.plan_views import print_plans

    print_plans(console, sessions)


def _print_plan_inline(console: Console, sessions: LocalSessionManager, prefix: str) -> None:
    from viettravel.cli.plan_views import print_plan

    print_plan(console, sessions, prefix)
