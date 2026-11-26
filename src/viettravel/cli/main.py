"""VietTravel CLI entry points and interactive REPL.

The CLI is a thin terminal layer: it renders protocol events, handles slash
commands, and delegates all persistence/session concerns to the session
module. No login is required - sessions are anonymous and stored locally
by default.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from rich.console import Console

from viettravel.agent.memory import ConversationMemory
from viettravel.agent.supervisor import SupervisorAgent
from viettravel.cli.commands import handle_command
from viettravel.config import get_settings
from viettravel.i18n.translate import set_lang, t
from viettravel.protocol.events import AskUser
from viettravel.session.manager import LocalSessionManager

console = Console()


async def _ask_user_callback(event: AskUser) -> str:
    # The question itself reaches the terminal through the event stream (the
    # renderer shows it); this callback only collects the answer.
    while True:
        if event.options:
            console.print(t("ask.choose_option"), style="dim")
        raw = await asyncio.to_thread(console.input, "[bold yellow]> [/]")
        answer = raw.strip()
        if not answer:
            continue
        if event.options and answer.isdigit() and 1 <= int(answer) <= len(event.options):
            opt = event.options[int(answer) - 1]
            return opt.value
        if answer or event.free_text_allowed:
            return answer


def cmd_plans(sessions: LocalSessionManager) -> None:
    from viettravel.cli.plan_views import print_plans

    print_plans(console, sessions)


def cmd_plan_show(sessions: LocalSessionManager, plan_id_prefix: str) -> None:
    from viettravel.cli.plan_views import print_plan

    print_plan(console, sessions, plan_id_prefix)


def cmd_sessions(sessions: LocalSessionManager) -> None:
    rows = sessions.list_chat_sessions()
    if not rows:
        console.print("No saved sessions yet.", style="yellow")
        return
    console.print("[bold]Sessions[/] (resume with: viettravel --resume <id>)")
    for r in rows[:10]:
        console.print(f"  {r['id']}  [dim]{r['messages']} messages[/]")


async def run_chat(json_mode: bool = False, resume_session: str | None = None) -> None:
    from viettravel.cli.renderer import EventRenderer

    renderer = EventRenderer(console)
    settings = get_settings()

    if json_mode:
        console.quiet = True  # only raw JSON goes to stdout

    sessions = LocalSessionManager()
    memory = ConversationMemory()
    if resume_session:
        existing = sessions.load_chat_session(resume_session)
        if existing is None:
            if not json_mode:
                console.print(f"No session '{resume_session}' found; starting fresh.", style="yellow")
        else:
            memory.load_from_session(existing)

    agent = SupervisorAgent(
        memory=memory,
        sessions=sessions,
        ask_user_callback=_ask_user_callback,
    )

    if not json_mode:
        console.print(f"[bold cyan]{t('app.title')}[/] [dim]({settings.openai_model})[/]")
        console.print(t("app.welcome") + "\n")

    loop = asyncio.get_running_loop()
    while True:
        try:
            user_input = await loop.run_in_executor(None, lambda: console.input("[bold green]You> [/]"))
        except (EOFError, KeyboardInterrupt):
            break
        user_input = user_input.strip()
        if not user_input:
            continue
        if user_input in ("/exit", "/quit", ":q"):
            break
        if user_input.startswith("/"):
            handled = handle_command(
                user_input,
                console=console,
                sessions=sessions,
                on_help=lambda: console.print(t("app.help")),
                on_lang=lambda code: (set_lang(code), console.print(f"Language: {code}")),
            )
            continue

        async for event in agent.chat(user_input):
            if json_mode:
                renderer.render_raw_json(event)
            else:
                renderer.render(event)

    if not json_mode:
        console.print(t("app.bye"), style="cyan")


def main() -> None:
    parser = argparse.ArgumentParser(prog="viettravel", description="VietTravel AI travel planner")
    parser.add_argument("--json", action="store_true", help="emit raw JSON events to stdout")
    parser.add_argument("--resume", metavar="SESSION_ID", help="resume a chat session")
    parser.add_argument("--lang", choices=["en", "vi"], help="UI language")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("plans")
    sub.add_parser("sessions")
    sub.add_parser("chat")
    plan_cmd = sub.add_parser("plan")
    plan_cmd.add_argument("id")

    args = parser.parse_args()

    if args.lang:
        set_lang(args.lang)

    sessions = LocalSessionManager()

    if args.command == "plans":
        cmd_plans(sessions)
    elif args.command == "sessions":
        cmd_sessions(sessions)
    elif args.command == "plan":
        cmd_plan_show(sessions, args.id)
    else:  # default: chat
        try:
            asyncio.run(run_chat(json_mode=args.json, resume_session=args.resume))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    sys.exit(main())
