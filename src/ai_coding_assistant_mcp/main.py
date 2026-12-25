"""Interactive CLI REPL for the MCP + Groq AI Coding Assistant."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_REPO_SLUG = "Krishna19960/test-buggy-repo"


def parse_repo_slug(raw: str) -> tuple[str, str]:
    """Parse an ``owner/repo`` string into ``(owner, repo)``."""
    cleaned = raw.strip()
    parts = [p.strip() for p in cleaned.split("/") if p.strip()]
    if len(parts) != 2:
        raise ValueError(f"Expected 'owner/repo' format, got {raw!r}.")
    return parts[0], parts[1]


def _print_help() -> None:
    print(
        "\nCommands:\n"
        "  /refresh         Reload the repository overview context from MCP\n"
        "  /clear           Clear conversation history (keeps repo context)\n"
        "  /review <path>   Run an explicit MCP code-review prompt on a file\n"
        "  /debug           Run an explicit MCP debugging prompt for a traceback\n"
        "  /help            Show available commands\n"
        "  /exit            Exit the assistant\n"
    )


async def run_cli(repo_slug: str | None = None) -> int:
    """Start the interactive terminal session connected to the MCP server."""
    llm = GroqLLMClient()

    if repo_slug is None:
        entered = input(f"Target repo (owner/repo) [{DEFAULT_REPO_SLUG}]: ").strip()
        repo_slug = entered or DEFAULT_REPO_SLUG

    owner, repo = parse_repo_slug(repo_slug)

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ai_coding_assistant_mcp.mcp_server"],
        cwd=PROJECT_ROOT,
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            agent = CodingAgent(session, llm, max_rounds=6, max_turns=6)

            overview = await agent.load_repo_context(owner, repo)
            print(f"\nConnected to {owner}/{repo}.")
            print("-" * 50)
            print(overview)
            print("-" * 50)
            _print_help()

            while True:
                try:
                    user_input = input("\nYou> ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\nGoodbye!")
                    break

                if not user_input:
                    continue

                lowered = user_input.lower()
                if lowered in {"/exit", "/quit"}:
                    print("Goodbye!")
                    break
                if lowered == "/help":
                    _print_help()
                    continue
                if lowered == "/clear":
                    agent.clear_history()
                    print("Conversation history cleared.")
                    continue
                if lowered == "/refresh":
                    overview = await agent.load_repo_context(owner, repo)
                    print("Repository overview refreshed:\n")
                    print(overview)
                    continue

                try:
                    if lowered.startswith("/review"):
                        target_path = user_input[len("/review") :].strip()
                        if not target_path:
                            print("Usage: /review <file_path>")
                            continue
                        answer = await agent.ask_with_prompt(
                            "code_review_prompt",
                            {"owner": owner, "repo": repo, "path": target_path},
                        )
                    elif lowered.startswith("/debug"):
                        tb_text = user_input[len("/debug") :].strip()
                        if not tb_text:
                            tb_text = input("Paste traceback (single line or summary): ").strip()
                        answer = await agent.ask_with_prompt(
                            "debug_error_prompt",
                            {"owner": owner, "repo": repo, "traceback_text": tb_text},
                        )
                    else:
                        answer = await agent.ask(user_input)
                except LLMClientError as exc:
                    print(f"\nAssistant Error: {exc}")
                    continue

                if agent.tool_history:
                    called = " -> ".join(step["name"] for step in agent.tool_history)
                    print(f"\n[Tools used: {called}]")
                print(f"\nAssistant>\n{answer}")

    return 0


def main() -> int:
    repo_arg = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        return asyncio.run(run_cli(repo_arg))
    except (ValueError, LLMClientError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
