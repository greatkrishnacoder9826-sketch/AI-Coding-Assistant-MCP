"""Offline unit tests for ai_coding_assistant_mcp.mcp_server."""

from __future__ import annotations

import base64
import unittest
from unittest.mock import patch

import httpx

from ai_coding_assistant_mcp import mcp_server
from ai_coding_assistant_mcp.github_client import GitHubClient


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class MCPServerTests(unittest.IsolatedAsyncioTestCase):
    """Tests for MCP tools, bonus resource, and controlled error handling."""

    def _mock_factory(self) -> GitHubClient:
        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path == "/repos/octocat/demo":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "octocat/demo",
                        "description": "Demo repo",
                        "private": False,
                        "default_branch": "main",
                        "language": "Python",
                        "stargazers_count": 5,
                        "forks_count": 1,
                        "open_issues_count": 0,
                        "html_url": "https://github.com/octocat/demo",
                    },
                )
            if path == "/repos/octocat/demo/branches":
                return httpx.Response(200, json=[{"name": "main"}])
            if path == "/repos/octocat/demo/contents":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "name": "app.py",
                            "path": "app.py",
                            "type": "file",
                            "size": 24,
                            "sha": "111",
                            "html_url": "https://github.com/octocat/demo/blob/main/app.py",
                        }
                    ],
                )
            if path == "/repos/octocat/demo/git/trees/HEAD":
                return httpx.Response(
                    200,
                    json={"tree": [{"path": "app.py", "type": "blob", "size": 24}]},
                )
            if path == "/repos/octocat/demo/contents/app.py":
                code = "def login_user():\n    pass\n"
                return httpx.Response(
                    200,
                    json={
                        "name": "app.py",
                        "path": "app.py",
                        "type": "file",
                        "size": len(code),
                        "sha": "111",
                        "encoding": "base64",
                        "content": _b64(code),
                        "html_url": "https://github.com/octocat/demo/blob/main/app.py",
                    },
                )
            if path == "/repos/octocat/private/contents":
                return httpx.Response(401, json={"message": "Bad credentials"})
            return httpx.Response(404, json={"message": "Not Found"})

        return GitHubClient(
            token="test-token",
            load_env=False,
            transport=httpx.MockTransport(handler),
        )

    async def test_tools_and_resource_registered(self) -> None:
        tools = await mcp_server.mcp.list_tools()
        tool_names = {tool.name for tool in tools}
        self.assertEqual(
            tool_names,
            {
                "list_repo_files",
                "read_repo_file",
                "search_repo_code",
                "inspect_error",
                "propose_edit",
            },
        )

        templates = await mcp_server.mcp.list_resource_templates()
        uris = {str(t.uri_template) for t in templates}
        self.assertIn("repo://{owner}/{repo}/overview", uris)

        prompts = await mcp_server.mcp.list_prompts()
        prompt_names = {p.name for p in prompts}
        self.assertEqual(prompt_names, {"code_review_prompt", "debug_error_prompt"})

        review_res = await mcp_server.mcp.get_prompt(
            "code_review_prompt",
            {"owner": "octocat", "repo": "demo", "path": "app.py"},
        )
        self.assertIn("app.py", review_res.messages[0].content.text)

        debug_res = await mcp_server.mcp.get_prompt(
            "debug_error_prompt",
            {"owner": "octocat", "repo": "demo", "traceback_text": "NameError: x"},
        )
        self.assertIn("NameError: x", debug_res.messages[0].content.text)

    async def test_tools_and_overview_resource_success(self) -> None:
        with patch.object(mcp_server, "_client_factory", self._mock_factory):
            listed = await mcp_server.list_repo_files("octocat", "demo")
            content = await mcp_server.read_repo_file("octocat", "demo", "app.py")
            searched = await mcp_server.search_repo_code("octocat", "demo", "login_user")
            overview = await mcp_server.get_repo_overview("octocat", "demo")

        self.assertIn("[file] app.py (24 bytes)", listed)
        self.assertIn("def login_user():", content)
        self.assertIn("app.py:1", searched)
        self.assertIn("# octocat/demo", overview)
        self.assertIn("Branches (up to 10): main", overview)

    async def test_controlled_errors_do_not_raise(self) -> None:
        with patch.object(mcp_server, "_client_factory", self._mock_factory):
            not_found = await mcp_server.read_repo_file("octocat", "demo", "missing.py")
            unauthorized = await mcp_server.list_repo_files("octocat", "private")
            bad_path = await mcp_server.read_repo_file("octocat", "demo", "../secret.py")
            empty_query = await mcp_server.search_repo_code("octocat", "demo", "   ")
            missing_overview = await mcp_server.get_repo_overview("octocat", "missing")

        self.assertIn("HTTP 404", not_found)
        self.assertIn("HTTP 401", unauthorized)
        self.assertIn("Invalid repository path", bad_path)
        self.assertIn("query must not be empty", empty_query)
        self.assertIn("HTTP 404", missing_overview)


if __name__ == "__main__":
    unittest.main()
