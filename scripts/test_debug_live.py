"""Live debugging test: run CodingAgent with inspect_error on dummy.py traceback."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.debugging import build_debug_prompt
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OWNER = "Krishna19960"
DEFAULT_REPO = "test-buggy-repo"
SAMPLE_TRACEBACK = (
    "Traceback (most recent call last):\n"
    '  File "dummy.py", line 4, in <module>\n'
    '    z = print("z",z)\n'
    "NameError: name 'z' is not defined"
)


async def run_live_debug(
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
    traceback_text: str = SAMPLE_TRACEBACK,
) -> int:
    """Connect to the MCP server over stdio and ask CodingAgent to diagnose a traceback."""
    llm = GroqLLMClient()
    prompt = build_debug_prompt(traceback_text, owner, repo)
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ai_coding_assistant_mcp.mcp_server"],
        cwd=PROJECT_ROOT,
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            agent = CodingAgent(session, llm, max_rounds=6)
            diagnosis = await agent.ask(prompt)

    print("=== Tool Execution Order ===")
    if not agent.tool_history:
        print("  (No tools called)")
    else:
        for idx, step in enumerate(agent.tool_history, start=1):
            print(f"  {idx}. {step['name']}({step['arguments']})")

    flow = " -> ".join([step["name"] for step in agent.tool_history] + ["Final Diagnosis"])
    print(f"\nFlow: {flow}\n")
    print("=== Structured Diagnosis ===")
    print(diagnosis)
    return 0


def main() -> int:
    try:
        return asyncio.run(run_live_debug())
    except LLMClientError as exc:
        print(f"LLM Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
