"""Unit tests for ai_coding_assistant_mcp.safe_edits and MCP propose_edit tool."""

from __future__ import annotations

import base64
import json
import unittest
from unittest.mock import patch

import httpx

from ai_coding_assistant_mcp import mcp_server
from ai_coding_assistant_mcp.github_client import GitHubClient, GitHubValidationError
from ai_coding_assistant_mcp.safe_edits import (
    ConcurrentEditError,
    EditRejectedError,
    NoChangesError,
    apply_edit_proposal,
    create_edit_proposal,
    generate_unified_diff,
)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class SafeEditsTests(unittest.IsolatedAsyncioTestCase):
    """Tests for diff generation, path/extension checks, SHA guard, and approval gate."""

    def test_generate_unified_diff(self) -> None:
        original = "x = 1\nz = print('z', z)\n"
        proposed = "x = 1\nz = x + 1\nprint('z', z)\n"
        diff = generate_unified_diff(original, proposed, "dummy.py")
        self.assertIn("--- a/dummy.py", diff)
        self.assertIn("+++ b/dummy.py", diff)
        self.assertIn("-z = print('z', z)", diff)
        self.assertIn("+z = x + 1", diff)
        self.assertIn("+print('z', z)", diff)

    async def test_rejects_path_traversal_unsupported_extension_and_no_changes(self) -> None:
        original_code = "print('ok')\n"

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/repos/octocat/demo":
                return httpx.Response(200, json={"default_branch": "main"})
            if request.url.path == "/repos/octocat/demo/contents/dummy.py":
                return httpx.Response(
                    200,
                    json={
                        "name": "dummy.py",
                        "path": "dummy.py",
                        "type": "file",
                        "size": len(original_code),
                        "sha": "sha1234567",
                        "encoding": "base64",
                        "content": _b64(original_code),
                    },
                )
            return httpx.Response(404, json={"message": "Not Found"})

        client = GitHubClient(
            token="test-token",
            load_env=False,
            transport=httpx.MockTransport(handler),
        )
        async with client:
            with self.assertRaises(GitHubValidationError):
                await create_edit_proposal(client, "octocat", "demo", "../secret.py", "x = 1\n")
            with self.assertRaises(GitHubValidationError):
                await create_edit_proposal(client, "octocat", "demo", "logo.png", "raw")
            with self.assertRaises(NoChangesError):
                await create_edit_proposal(client, "octocat", "demo", "dummy.py", original_code)

    async def test_unapproved_proposal_performs_zero_writes(self) -> None:
        original_code = "z = print('z', z)\n"
        requests_log: list[tuple[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests_log.append((request.method, request.url.path))
            if request.url.path == "/repos/octocat/demo":
                return httpx.Response(200, json={"default_branch": "main"})
            if request.url.path == "/repos/octocat/demo/contents/dummy.py":
                return httpx.Response(
                    200,
                    json={
                        "name": "dummy.py",
                        "path": "dummy.py",
                        "type": "file",
                        "size": len(original_code),
                        "sha": "origsha1234",
                        "encoding": "base64",
                        "content": _b64(original_code),
                    },
                )
            return httpx.Response(404, json={"message": "Not Found"})

        client = GitHubClient(
            token="test-token",
            load_env=False,
            transport=httpx.MockTransport(handler),
        )
        async with client:
            proposal = await create_edit_proposal(
                client,
                "octocat",
                "demo",
                "dummy.py",
                "z = 0\nprint('z', z)\n",
                summary="Fix NameError",
            )
            proposal_two = await create_edit_proposal(
                client,
                "octocat",
                "demo",
                "dummy.py",
                "z = 0\nprint('z', z)\n",
                summary="Fix NameError",
            )
            self.assertNotEqual(proposal.branch_name, proposal_two.branch_name)
            self.assertRegex(proposal.branch_name, r"^fix/dummy-origsha-[0-9a-f]{6}$")
            with self.assertRaises(EditRejectedError):
                await apply_edit_proposal(client, proposal, approved=False)

        write_methods = [m for m, _ in requests_log if m != "GET"]
        self.assertEqual(write_methods, [])

    async def test_concurrent_change_sha_mismatch_aborts_before_write(self) -> None:
        original_code = "z = print('z', z)\n"
        get_file_calls = 0
        requests_log: list[tuple[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal get_file_calls
            requests_log.append((request.method, request.url.path))
            if request.url.path == "/repos/octocat/demo":
                return httpx.Response(200, json={"default_branch": "main"})
            if request.url.path == "/repos/octocat/demo/contents/dummy.py":
                get_file_calls += 1
                sha = "origsha111" if get_file_calls == 1 else "changedsha999"
                return httpx.Response(
                    200,
                    json={
                        "name": "dummy.py",
                        "path": "dummy.py",
                        "type": "file",
                        "size": len(original_code),
                        "sha": sha,
                        "encoding": "base64",
                        "content": _b64(original_code),
                    },
                )
            return httpx.Response(404, json={"message": "Not Found"})

        client = GitHubClient(
            token="test-token",
            load_env=False,
            transport=httpx.MockTransport(handler),
        )
        async with client:
            proposal = await create_edit_proposal(
                client,
                "octocat",
                "demo",
                "dummy.py",
                "z = 1\n",
            )
            with self.assertRaises(ConcurrentEditError):
                await apply_edit_proposal(client, proposal, approved=True)

        write_methods = [m for m, _ in requests_log if m != "GET"]
        self.assertEqual(write_methods, [])

    async def test_approved_proposal_runs_branch_commit_pr_sequence(self) -> None:
        original_code = "z = print('z', z)\n"
        call_sequence: list[tuple[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            call_sequence.append((request.method, request.url.path))
            if request.method == "GET" and request.url.path == "/repos/octocat/demo":
                return httpx.Response(200, json={"default_branch": "main"})
            if request.method == "GET" and request.url.path == "/repos/octocat/demo/contents/dummy.py":
                return httpx.Response(
                    200,
                    json={
                        "name": "dummy.py",
                        "path": "dummy.py",
                        "type": "file",
                        "size": len(original_code),
                        "sha": "origsha1234",
                        "encoding": "base64",
                        "content": _b64(original_code),
                    },
                )
            if request.method == "GET" and request.url.path == "/repos/octocat/demo/git/ref/heads/main":
                return httpx.Response(200, json={"object": {"sha": "basecommit777"}})
            if request.method == "POST" and request.url.path == "/repos/octocat/demo/git/refs":
                body = json.loads(request.content.decode("utf-8"))
                self.assertEqual(body["ref"], "refs/heads/fix/dummy-nameerror")
                self.assertEqual(body["sha"], "basecommit777")
                return httpx.Response(201, json={"ref": body["ref"]})
            if request.method == "PUT" and request.url.path == "/repos/octocat/demo/contents/dummy.py":
                body = json.loads(request.content.decode("utf-8"))
                self.assertEqual(body["branch"], "fix/dummy-nameerror")
                self.assertEqual(body["sha"], "origsha1234")
                decoded = base64.b64decode(body["content"]).decode("utf-8")
                self.assertEqual(decoded, "z = 1\nprint('z', z)\n")
                return httpx.Response(200, json={"commit": {"sha": "newcommit888"}})
            if request.method == "POST" and request.url.path == "/repos/octocat/demo/pulls":
                body = json.loads(request.content.decode("utf-8"))
                self.assertEqual(body["head"], "fix/dummy-nameerror")
                self.assertEqual(body["base"], "main")
                return httpx.Response(
                    201,
                    json={
                        "number": 42,
                        "html_url": "https://github.com/octocat/demo/pull/42",
                    },
                )
            return httpx.Response(404, json={"message": "Not Found"})

        client = GitHubClient(
            token="test-token",
            load_env=False,
            transport=httpx.MockTransport(handler),
        )
        async with client:
            proposal = await create_edit_proposal(
                client,
                "octocat",
                "demo",
                "dummy.py",
                "z = 1\nprint('z', z)\n",
                summary="Fix NameError in dummy.py",
                branch_name="fix/dummy-nameerror",
            )
            result = await apply_edit_proposal(client, proposal, approved=True)

        self.assertTrue(result["applied"])
        self.assertEqual(result["pr_number"], 42)
        self.assertEqual(result["pr_url"], "https://github.com/octocat/demo/pull/42")
        self.assertEqual(result["commit_sha"], "newcommit888")

        write_sequence = [(m, p) for m, p in call_sequence if m != "GET"]
        self.assertEqual(
            write_sequence,
            [
                ("POST", "/repos/octocat/demo/git/refs"),
                ("PUT", "/repos/octocat/demo/contents/dummy.py"),
                ("POST", "/repos/octocat/demo/pulls"),
            ],
        )

    async def test_mcp_propose_edit_tool_is_read_only(self) -> None:
        original_code = "z = print('z', z)\n"
        requests_log: list[tuple[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests_log.append((request.method, request.url.path))
            if request.url.path == "/repos/octocat/demo":
                return httpx.Response(200, json={"default_branch": "main"})
            if request.url.path == "/repos/octocat/demo/contents/dummy.py":
                return httpx.Response(
                    200,
                    json={
                        "name": "dummy.py",
                        "path": "dummy.py",
                        "type": "file",
                        "size": len(original_code),
                        "sha": "origsha1234",
                        "encoding": "base64",
                        "content": _b64(original_code),
                    },
                )
            return httpx.Response(404, json={"message": "Not Found"})

        def factory() -> GitHubClient:
            return GitHubClient(
                token="test-token",
                load_env=False,
                transport=httpx.MockTransport(handler),
            )

        with patch.object(mcp_server, "_client_factory", factory):
            output = await mcp_server.propose_edit(
                "octocat",
                "demo",
                "dummy.py",
                "z = 1\nprint('z', z)\n",
                summary="Fix NameError",
            )
            bad_output = await mcp_server.propose_edit(
                "octocat",
                "demo",
                "../secret.py",
                "x = 1\n",
            )

        self.assertIn("NO changes written", output)
        self.assertIn("-z = print('z', z)", output)
        self.assertIn("+z = 1", output)
        self.assertIn("Invalid repository path", bad_output)
        self.assertEqual([m for m, _ in requests_log if m != "GET"], [])


if __name__ == "__main__":
    unittest.main()
