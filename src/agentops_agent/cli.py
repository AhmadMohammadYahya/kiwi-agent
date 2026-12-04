"""CLI entrypoint for the AgentOps Course Agent."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

from .agent import CodingAgent
from .config import AgentConfig
from .events import (
    AgentError,
    AgentEvent,
    AssistantMessage,
    StepStarted,
    SystemNotice,
    ToolCallFinished,
    ToolCallStarted,
)
from .tui import AgentOpsTUI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentops-agent",
        description="AgentOps Course Agent — Sandboxed coding agent with green Textual TUI.",
    )
    parser.add_argument(
        "-w",
        "--workspace",
        type=Path,
        default=Path.cwd(),
        help="Workspace directory to sandbox the agent to (default: current directory).",
    )
    parser.add_argument(
        "-m",
        "--model",
        type=str,
        default=None,
        help="LiteLLM model name (e.g. openai/gpt-4o-mini, anthropic/claude-sonnet-4-20250514, gemini/gemini-2.5-flash).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=None,
        help="Maximum reasoning/tool steps per user turn.",
    )
    parser.add_argument(
        "--max-context-tokens",
        type=int,
        default=None,
        help="Token budget before automatic context compaction.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="Default shell command timeout in seconds.",
    )
    parser.add_argument(
        "--allow-network",
        action="store_true",
        help="Allow network CLI commands (curl, wget, etc.) in command guardrails.",
    )
    parser.add_argument(
        "--no-auto-checkpoint",
        action="store_true",
        help="Disable automatic checkpointing before each turn.",
    )
    parser.add_argument(
        "--once",
        type=str,
        default=None,
        help="Run a single prompt non-interactively and print trace + answer.",
    )
    return parser


def _print_cli_event(event: AgentEvent) -> None:
    if isinstance(event, StepStarted):
        print(f"\n[Step {event.step}/{event.max_steps} | ctx ~{event.context_tokens} tok]")
    elif isinstance(event, ToolCallStarted):
        print(f"  -> {event.tool_name}({event.arguments})")
    elif isinstance(event, ToolCallFinished):
        status = "OK" if event.ok else "ERR"
        print(f"  <- {event.tool_name} [{status} {event.duration_ms:.0f}ms]")
    elif isinstance(event, AssistantMessage):
        print(f"\n{event.content}")
    elif isinstance(event, SystemNotice):
        print(f"[Notice] {event.message}")
    elif isinstance(event, AgentError):
        print(f"[Error] {event.message}")


def main(argv: list[str] | None = None) -> None:
    load_dotenv()
    args = build_parser().parse_args(argv)

    config_kwargs: dict[str, object] = {
        "workspace": args.workspace.expanduser().resolve(),
        "allow_network_commands": args.allow_network,
        "auto_checkpoint": not args.no_auto_checkpoint,
    }
    if args.model:
        config_kwargs["model"] = args.model
    elif os.getenv("AGENTOPS_MODEL"):
        config_kwargs["model"] = os.environ["AGENTOPS_MODEL"]
    if args.max_steps is not None:
        config_kwargs["max_steps"] = args.max_steps
    if args.max_context_tokens is not None:
        config_kwargs["max_context_tokens"] = args.max_context_tokens
    if args.timeout is not None:
        config_kwargs["command_timeout"] = args.timeout

    config = AgentConfig(**config_kwargs)  # type: ignore[arg-type]
    agent = CodingAgent(config)

    if args.once:
        agent.run_turn(args.once, on_event=_print_cli_event)
        print(f"\nUsage: {agent.usage.format_compact()}")
        return

    app = AgentOpsTUI(agent)
    app.run()


if __name__ == "__main__":
    main()
