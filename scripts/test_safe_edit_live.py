"""Live safe-edit workflow with human approval gate and PR creation."""

from __future__ import annotations

import asyncio
import sys

from ai_coding_assistant_mcp.github_client import (
    GitHubAPIError,
    GitHubClient,
    GitHubValidationError,
)
from ai_coding_assistant_mcp.safe_edits import (
    SafeEditError,
    apply_edit_proposal,
    create_edit_proposal,
)

DEFAULT_OWNER = "Krishna19960"
DEFAULT_REPO = "test-buggy-repo"
DEFAULT_PATH = "dummy.py"
PROPOSED_DUMMY_FIX = (
    'x = int(input("Enter the number 1: "))\n'
    'y = int(input("Enter the number 2: "))\n'
    "\n"
    "z = x + y\n"
    'print("z", z)\n'
)


async def run_safe_edit_cli(
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
    path: str = DEFAULT_PATH,
    proposed_content: str = PROPOSED_DUMMY_FIX,
) -> int:
    """Propose an edit, show unified diff, ask y/n approval, and open a PR if approved."""
    async with GitHubClient() as client:
        proposal = await create_edit_proposal(
            client,
            owner,
            repo,
            path,
            proposed_content,
            summary="Fix NameError by computing z = x + y before printing",
            commit_message="Fix NameError in dummy.py by computing z before print",
        )

        print(f"Repository : {proposal.owner}/{proposal.repo}")
        print(f"Target file: {proposal.path} (SHA: {proposal.original_sha[:7]})")
        print(f"Base branch: {proposal.base_branch}")
        print(f"New branch : {proposal.branch_name}")
        print("\n=== Unified Diff Preview ===")
        print(proposal.diff)
        print("============================\n")

        answer = input("Apply this edit and open a PR? (y/n): ").strip().lower()
        approved = answer in {"y", "yes"}

        if not approved:
            try:
                await apply_edit_proposal(client, proposal, approved=False)
            except SafeEditError as exc:
                print(f"Cancelled: {exc}")
            return 0

        result = await apply_edit_proposal(
            client,
            proposal,
            approved=True,
            pr_title="Fix NameError in dummy.py",
        )
        print("\nPull Request created successfully!")
        print(f"  Branch    : {result['branch']}")
        print(f"  Commit SHA: {result['commit_sha']}")
        print(f"  PR #{result['pr_number']}: {result['pr_url']}")
        return 0


def main() -> int:
    try:
        return asyncio.run(run_safe_edit_cli())
    except (GitHubValidationError, GitHubAPIError, SafeEditError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
