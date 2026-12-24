"""Direct MCP Client test over stdio against mcp_server.py (without an LLM)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OWNER = "Krishna19960"
DEFAULT_REPO = "test-buggy-repo"


def _extract_text(result: object) -> str:
    """Extract concatenated text blocks from an MCP CallToolResult or ReadResourceResult."""
    content = getattr(result, "content", None)
    if content:
        parts = [getattr(item, "text", str(item)) for item in content]
        return "\n".join(parts)

    contents = getattr(result, "contents", None)
    if contents:
        parts = [getattr(item, "text", str(item)) for item in contents]
        return "\n".join(parts)

    return str(result)


async def run_mcp_client_test(
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
) -> int:
    """Connect to the MCP server over stdio and exercise all tools and resources."""
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ai_coding_assistant_mcp.mcp_server"],
        cwd=PROJECT_ROOT,
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # 1. Discover tools
            tools_result = await session.list_tools()
            tool_names = [tool.name for tool in tools_result.tools]
            print("Discovered tools:", tool_names)

            expected_tools = {"list_repo_files", "read_repo_file", "search_repo_code"}
            missing = expected_tools - set(tool_names)
            if missing:
                print(f"ERROR: Missing expected tools: {sorted(missing)}", file=sys.stderr)
                return 1

            # 2. Discover resource template (bonus challenge)
            templates_result = await session.list_resource_templates()
            template_uris = [str(t.uri_template) for t in templates_result.resource_templates]
            print("Discovered resource templates:", template_uris)

            # 3. Call list_repo_files
            print("\n=== call_tool: list_repo_files ===")
            list_res = await session.call_tool(
                "list_repo_files",
                {"owner": owner, "repo": repo, "path": ""},
            )
            print(_extract_text(list_res))

            # 4. Call search_repo_code
            print("\n=== call_tool: search_repo_code ===")
            search_res = await session.call_tool(
                "search_repo_code",
                {"owner": owner, "repo": repo, "query": "print", "case_sensitive": False},
            )
            print(_extract_text(search_res))

            # 5. Call read_repo_file
            print("\n=== call_tool: read_repo_file ===")
            read_res = await session.call_tool(
                "read_repo_file",
                {"owner": owner, "repo": repo, "path": "dummy.py"},
            )
            print(_extract_text(read_res))

            # 6. Read bonus resource repo://{owner}/{repo}/overview
            print("\n=== read_resource: repo overview ===")
            overview_res = await session.read_resource(f"repo://{owner}/{repo}/overview")
            print(_extract_text(overview_res))

            # 7. Verify controlled error handling (invalid path should not crash server)
            print("\n=== call_tool: controlled error check ===")
            err_res = await session.call_tool(
                "read_repo_file",
                {"owner": owner, "repo": repo, "path": "../secret.py"},
            )
            print(_extract_text(err_res))

    return 0


def main() -> int:
    owner = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OWNER
    repo = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_REPO
    return asyncio.run(run_mcp_client_test(owner, repo))


if __name__ == "__main__":
    raise SystemExit(main())
