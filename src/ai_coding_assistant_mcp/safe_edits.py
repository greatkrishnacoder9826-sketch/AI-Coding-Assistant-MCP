"""Safe code-change proposals, unified diff previews, and approval-gated PR application."""

from __future__ import annotations

import difflib
import re
import secrets
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from ai_coding_assistant_mcp.code_search import ALLOWED_EXTENSIONS, ALLOWED_FILENAMES
from ai_coding_assistant_mcp.github_client import (
    DEFAULT_MAX_FILE_BYTES,
    GitHubClient,
    GitHubValidationError,
    _normalize_repo_path,
)


class SafeEditError(Exception):
    """Base exception for safe edit proposal and application failures."""


class NoChangesError(SafeEditError):
    """Raised when proposed content matches the original file content."""


class EditRejectedError(SafeEditError):
    """Raised when an edit proposal is applied without explicit approval."""


class ConcurrentEditError(SafeEditError):
    """Raised when the target file changed on GitHub since the proposal was created."""


@dataclass(frozen=True)
class EditProposal:
    """Immutable read-only edit proposal ready for human review."""

    owner: str
    repo: str
    path: str
    original_content: str
    proposed_content: str
    original_sha: str
    diff: str
    branch_name: str
    commit_message: str
    base_branch: str = "main"
    summary: str = ""


def validate_edit_path(path: str) -> str:
    """Validate that ``path`` is a safe in-repo text/code file path."""
    norm_path = _normalize_repo_path(path)
    if not norm_path:
        raise GitHubValidationError("path must point to a file, not the repository root.")

    posix_path = PurePosixPath(norm_path)
    if posix_path.name in ALLOWED_FILENAMES:
        return norm_path

    if posix_path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise GitHubValidationError(
            f"Unsupported file extension for editing: {posix_path.suffix or '<none>'!r} ({norm_path})."
        )
    return norm_path


def generate_unified_diff(original: str, proposed: str, path: str) -> str:
    """Generate a standard unified diff string between ``original`` and ``proposed``."""
    diff_lines = difflib.unified_diff(
        original.splitlines(),
        proposed.splitlines(),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        lineterm="",
    )
    return "\n".join(diff_lines)


def _slugify_branch_segment(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:32] or "update"


async def create_edit_proposal(
    client: GitHubClient,
    owner: str,
    repo: str,
    path: str,
    proposed_content: str,
    *,
    summary: str = "",
    branch_name: str | None = None,
    base_branch: str | None = None,
    commit_message: str | None = None,
) -> EditProposal:
    """Fetch current file + SHA from GitHub and construct a read-only ``EditProposal``."""
    norm_path = validate_edit_path(path)
    if not isinstance(proposed_content, str):
        raise GitHubValidationError("proposed_content must be a string.")
    if len(proposed_content.encode("utf-8")) > DEFAULT_MAX_FILE_BYTES:
        raise GitHubValidationError(
            f"proposed_content exceeds maximum allowed size ({DEFAULT_MAX_FILE_BYTES} bytes)."
        )

    if base_branch and base_branch.strip():
        resolved_base = base_branch.strip()
    else:
        repo_info = await client.get_repo(owner, repo)
        resolved_base = str(repo_info.get("default_branch") or "main")

    file_data = await client.get_file_content(owner, repo, norm_path, ref=resolved_base)
    original_content = file_data["content"]
    original_sha = str(file_data.get("sha") or "")
    if not original_sha:
        raise SafeEditError(f"Could not determine blob SHA for {norm_path!r}.")

    if original_content == proposed_content:
        raise NoChangesError(f"No changes detected in {norm_path!r}; proposal not needed.")

    diff = generate_unified_diff(original_content, proposed_content, norm_path)
    clean_summary = summary.strip()
    resolved_commit = (
        commit_message.strip()
        if commit_message and commit_message.strip()
        else (clean_summary or f"Fix {norm_path}")
    )

    if branch_name and branch_name.strip():
        resolved_branch = branch_name.strip()
    else:
        slug = _slugify_branch_segment(PurePosixPath(norm_path).stem)
        suffix = secrets.token_hex(3)
        resolved_branch = f"fix/{slug}-{original_sha[:7]}-{suffix}"

    return EditProposal(
        owner=owner.strip(),
        repo=repo.strip(),
        path=norm_path,
        original_content=original_content,
        proposed_content=proposed_content,
        original_sha=original_sha,
        diff=diff,
        branch_name=resolved_branch,
        commit_message=resolved_commit,
        base_branch=resolved_base,
        summary=clean_summary,
    )


async def apply_edit_proposal(
    client: GitHubClient,
    proposal: EditProposal,
    *,
    approved: bool,
    pr_title: str | None = None,
    pr_body: str | None = None,
) -> dict[str, Any]:
    """Apply an ``EditProposal`` only when ``approved=True`` and SHA still matches.

    Sequence when approved:
    1. Re-fetch file SHA and abort with ``ConcurrentEditError`` if modified.
    2. Create ``proposal.branch_name`` from ``proposal.base_branch``.
    3. Commit ``proposal.proposed_content`` to ``proposal.branch_name``.
    4. Open a Pull Request into ``proposal.base_branch`` and return the PR details.
    """
    if not approved:
        raise EditRejectedError("Edit proposal was rejected (approved=False); repository left untouched.")

    latest_file = await client.get_file_content(
        proposal.owner,
        proposal.repo,
        proposal.path,
        ref=proposal.base_branch,
    )
    latest_sha = str(latest_file.get("sha") or "")
    if latest_sha != proposal.original_sha:
        raise ConcurrentEditError(
            f"Concurrent modification detected for {proposal.path!r}: "
            f"expected SHA {proposal.original_sha[:7]}, found {latest_sha[:7]}. "
            "Aborted without writing."
        )

    await client.create_branch(
        proposal.owner,
        proposal.repo,
        proposal.branch_name,
        base_branch=proposal.base_branch,
    )

    commit_result = await client.update_file_content(
        proposal.owner,
        proposal.repo,
        proposal.path,
        proposal.proposed_content,
        proposal.commit_message,
        proposal.branch_name,
        proposal.original_sha,
    )

    resolved_pr_title = (pr_title or proposal.commit_message).strip()
    resolved_pr_body = (
        pr_body.strip()
        if pr_body and pr_body.strip()
        else (
            f"Proposed change for `{proposal.path}`.\n\n"
            + (f"Summary: {proposal.summary}\n\n" if proposal.summary else "")
            + f"```diff\n{proposal.diff}\n```"
        )
    )

    pr_result = await client.create_pull_request(
        proposal.owner,
        proposal.repo,
        title=resolved_pr_title,
        head=proposal.branch_name,
        base=proposal.base_branch,
        body=resolved_pr_body,
    )

    commit_sha = ((commit_result or {}).get("commit") or {}).get("sha")
    return {
        "applied": True,
        "branch": proposal.branch_name,
        "base_branch": proposal.base_branch,
        "commit_sha": commit_sha,
        "pr_number": pr_result.get("number"),
        "pr_url": pr_result.get("html_url"),
    }
