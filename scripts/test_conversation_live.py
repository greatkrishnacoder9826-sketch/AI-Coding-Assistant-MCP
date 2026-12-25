"""Live multi-turn follow-up conversation test using MCP + GroqLLMClient."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OWNER = "Krishna19960"
DEFAULT_REPO = "test-buggy-repo"

TURN_1_PROMPT = "Find where print is used in Krishna19960/test-buggy-repo."
TURN_2_PROMPT = "Explain the bug in that file and suggest a minimal fix."


async def run_live_conversation(
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
) -> int:
    """Run a 2-turn conversation verifying follow-up context without repeating filename."""
    llm = GroqLLMClient()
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
            print("=== Loaded Repo Overview ===")
            print(overview)

            print(f"\n=== Turn 1 User ===\n{TURN_1_PROMPT}")
            answer_1 = await agent.ask(TURN_1_PROMPT)
            print("Turn 1 Tools:", [step["name"] for step in agent.tool_history])
            print(f"=== Turn 1 Assistant ===\n{answer_1}")

            print(f"\n=== Turn 2 User (no filename repeated) ===\n{TURN_2_PROMPT}")
            answer_2 = await agent.ask(TURN_2_PROMPT)
            print("Turn 2 Tools:", [step["name"] for step in agent.tool_history])
            print(f"=== Turn 2 Assistant ===\n{answer_2}")
            print(f"\nMemory turns stored: {agent.memory.turn_count}")

    return 0


def main() -> int:
    try:
        return asyncio.run(run_live_conversation())
    except LLMClientError as exc:
        print(f"LLM Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
