"""Repeatable 60-90 second portfolio demo against Krishna19960/test-buggy-repo."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.github_client import GitHubClient
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError
from ai_coding_assistant_mcp.safe_edits import (
    SafeEditError,
    apply_edit_proposal,
    create_edit_proposal,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OWNER = "Krishna19960"
DEFAULT_REPO = "test-buggy-repo"
SAMPLE_TRACEBACK = (
    "Traceback (most recent call last):\n"
    '  File "dummy.py", line 4, in <module>\n'
    '    z = print("z",z)\n'
    "NameError: name 'z' is not defined"
)
PROPOSED_FIX = (
    'x = int(input("Enter the number 1: "))\n'
    'y = int(input("Enter the number 2: "))\n'
    "\n"
    "z = x + y\n"
    'print("z", z)\n'
)


def _banner(title: str) -> None:
    print("\n" + "=" * 64)
    print(f"  {title}")
    print("=" * 64)


async def run_portfolio_demo(
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
    *,
    auto_approve: bool = False,
) -> int:
    """Run the 3-act portfolio demo: Search/Follow-up -> Debug -> Safe-Edit PR Gate."""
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

            # Act 1: Repo Overview + Search + Follow-up
            _banner("ACT 1: Repo Overview, Search & Follow-Up Context")
            overview = await agent.load_repo_context(owner, repo)
            print(overview)

            q1 = f"Find where print is used in {owner}/{repo}."
            print(f"\nYou> {q1}")
            a1 = await agent.ask(q1)
            print(f"[Tools: {[s['name'] for s in agent.tool_history]}]")
            print(f"Assistant>\n{a1}")

            q2 = "Explain the bug in that file in 2 concise sentences."
            print(f"\nYou> {q2}")
            a2 = await agent.ask(q2)
            print(f"Assistant>\n{a2}")

            # Act 2: Debugging Support (/debug)
            _banner("ACT 2: Traceback Diagnosis (/debug -> inspect_error)")
            print(f"Traceback:\n{SAMPLE_TRACEBACK}\n")
            diagnosis = await agent.ask_with_prompt(
                "debug_error_prompt",
                {"owner": owner, "repo": repo, "traceback_text": SAMPLE_TRACEBACK},
            )
            print(f"[Tools: {[s['name'] for s in agent.tool_history]}]")
            print(f"Assistant>\n{diagnosis}")

            # Act 3: Safe Edit Preview -> Reject (n) -> Approve (y)
            _banner("ACT 3: Safe Edit Proposal & Human Approval Gate")
            async with GitHubClient() as gh_client:
                proposal = await create_edit_proposal(
                    gh_client,
                    owner,
                    repo,
                    "dummy.py",
                    PROPOSED_FIX,
                    summary="Fix NameError by computing z = x + y before print",
                )
                print(f"Target: {proposal.owner}/{proposal.repo}:{proposal.path}")
                print(f"Branch: {proposal.branch_name} -> {proposal.base_branch}\n")
                print(proposal.diff)

                print("\n--- Demo Step 3a: Simulating rejection ('n') ---")
                try:
                    await apply_edit_proposal(gh_client, proposal, approved=False)
                except SafeEditError as exc:
                    print(f"Cancelled: {exc}")

                print("\n--- Demo Step 3b: Approval Gate ('y' to open real PR) ---")
                if auto_approve:
                    choice = "y"
                else:
                    choice = input("Apply this edit and open a PR now? (y/n): ").strip().lower()

                if choice in {"y", "yes"}:
                    result = await apply_edit_proposal(
                        gh_client,
                        proposal,
                        approved=True,
                        pr_title="Fix NameError in dummy.py (Portfolio Demo)",
                    )
                    print(f"PR #{result['pr_number']} opened: {result['pr_url']}")
                else:
                    print("Skipped live PR creation (repository untouched).")

    _banner("DEMO COMPLETE")
    return 0


def main() -> int:
    auto_flag = "--auto" in sys.argv
    try:
        return asyncio.run(run_portfolio_demo(auto_approve=auto_flag))
    except (LLMClientError, SafeEditError) as exc:
        print(f"Demo Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
