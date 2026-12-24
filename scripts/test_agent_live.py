"""Live multi-tool agent test connecting MCP Server (stdio) + GroqLLMClient."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROMPT = (
    "Search where print is used in Krishna19960/test-buggy-repo, "
    "then read that file and explain the bug."
)


async def run_live_agent(prompt: str = DEFAULT_PROMPT) -> int:
    """Connect to mcp_server over stdio and run a multi-tool CodingAgent turn."""
    llm = GroqLLMClient()
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ai_coding_assistant_mcp.mcp_server"],
        cwd=PROJECT_ROOT,
    )

    print(f"Question: {prompt}\n")
    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            agent = CodingAgent(session, llm, max_rounds=6)
            final_answer = await agent.ask(prompt)

    print("=== Tool Execution Order ===")
    if not agent.tool_history:
        print("  (No tools called)")
    else:
        for idx, step in enumerate(agent.tool_history, start=1):
            print(f"  {idx}. {step['name']}({step['arguments']})")

    flow = " -> ".join([step["name"] for step in agent.tool_history] + ["Final Answer"])
    print(f"\nFlow: {flow}\n")
    print("=== Final Answer ===")
    print(final_answer)
    return 0


def main() -> int:
    prompt = " ".join(sys.argv[1:]).strip() or DEFAULT_PROMPT
    try:
        return asyncio.run(run_live_agent(prompt))
    except LLMClientError as exc:
        print(f"LLM Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
