"""Unit tests for ai_coding_assistant_mcp.github_client."""

from __future__ import annotations

import base64
import json
import unittest

import httpx

from ai_coding_assistant_mcp.github_client import (
    GitHubAPIError,
    GitHubAuthError,
    GitHubClient,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubValidationError,
)


class GitHubClientTests(unittest.IsolatedAsyncioTestCase):
    """Tests for async GitHubClient using httpx.MockTransport."""

    def _make_client(
        self,
        handler: httpx.AsyncBaseTransport | object,
        *,
        token: str | None = "test-token",
    ) -> GitHubClient:
        transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
        return GitHubClient(token=token, load_env=False, transport=transport)

    async def test_get_repo_and_headers(self) -> None:
        seen_auth: str | None = None

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal seen_auth
            seen_auth = request.headers.get("Authorization")
            self.assertEqual(request.url.path, "/repos/octocat/hello-world")
            return httpx.Response(200, json={"full_name": "octocat/hello-world"})

        async with self._make_client(handler) as client:
            repo = await client.get_repo("octocat", "hello-world")

        self.assertEqual(repo["full_name"], "octocat/hello-world")
        self.assertEqual(seen_auth, "Bearer test-token")

    async def test_repr_does_not_leak_token(self) -> None:
        client = GitHubClient(token="ghp_supersecret123", load_env=False)
        self.assertNotIn("ghp_supersecret123", repr(client))
        self.assertIn("authenticated", repr(client))

    async def test_list_branches_and_directory(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/repos/octocat/demo/branches":
                return httpx.Response(200, json=[{"name": "main"}])
            if request.url.path == "/repos/octocat/demo/contents/src":
                self.assertEqual(request.url.params.get("ref"), "main")
                return httpx.Response(
                    200,
                    json=[
                        {
                            "name": "app.py",
                            "path": "src/app.py",
                            "type": "file",
                            "size": 42,
                            "sha": "abc",
                            "html_url": "https://github.com/octocat/demo/blob/main/src/app.py",
                        }
                    ],
                )
            return httpx.Response(404, json={"message": "Not Found"})

        async with self._make_client(handler) as client:
            branches = await client.list_branches("octocat", "demo")
            entries = await client.list_directory("octocat", "demo", "src", ref="main")

        self.assertEqual(branches, [{"name": "main"}])
        self.assertEqual(entries[0]["path"], "src/app.py")
        self.assertEqual(entries[0]["type"], "file")

    async def test_get_file_content_decodes_utf8(self) -> None:
        source_text = "print('Namaste 🌍')\n"
        encoded = base64.b64encode(source_text.encode("utf-8")).decode("ascii")

        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/repos/octocat/demo/contents/src/main.py")
            return httpx.Response(
                200,
                json={
                    "name": "main.py",
                    "path": "src/main.py",
                    "type": "file",
                    "size": len(source_text.encode("utf-8")),
                    "sha": "deadbeef",
                    "encoding": "base64",
                    "content": encoded,
                    "html_url": "https://github.com/octocat/demo/blob/main/src/main.py",
                },
            )

        async with self._make_client(handler) as client:
            result = await client.get_file_content("octocat", "demo", "/src/main.py")

        self.assertEqual(result["content"], source_text)
        self.assertEqual(result["sha"], "deadbeef")

    async def test_get_file_content_rejects_oversized_and_binary_and_traversal(self) -> None:
        binary_encoded = base64.b64encode(b"\xff\xfe\x00\x01").decode("ascii")

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/big.py"):
                return httpx.Response(
                    200,
                    json={
                        "name": "big.py",
                        "path": "big.py",
                        "type": "file",
                        "size": 5000,
                        "encoding": "base64",
                        "content": "",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "name": "image.bin",
                    "path": "image.bin",
                    "type": "file",
                    "size": 4,
                    "encoding": "base64",
                    "content": binary_encoded,
                },
            )

        async with self._make_client(handler) as client:
            with self.assertRaises(GitHubValidationError):
                await client.get_file_content("octocat", "demo", "../secret.py")
            with self.assertRaises(GitHubValidationError):
                await client.get_file_content("octocat", "demo", "big.py", max_bytes=100)
            with self.assertRaises(GitHubValidationError):
                await client.get_file_content("octocat", "demo", "image.bin")

    async def test_issues_filters_prs_and_creates_issue(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET" and request.url.path == "/repos/octocat/demo/issues":
                return httpx.Response(
                    200,
                    json=[
                        {"number": 1, "title": "Bug"},
                        {"number": 2, "title": "PR item", "pull_request": {"url": "..."}},
                    ],
                )
            if request.method == "POST" and request.url.path == "/repos/octocat/demo/issues":
                body = json.loads(request.content.decode("utf-8"))
                self.assertEqual(body["title"], "Fix bug")
                return httpx.Response(201, json={"number": 3, "title": body["title"]})
            return httpx.Response(404, json={"message": "Not Found"})

        async with self._make_client(handler) as client:
            issues = await client.list_issues("octocat", "demo")
            all_items = await client.list_issues("octocat", "demo", include_pull_requests=True)
            created = await client.create_issue("octocat", "demo", "Fix bug", body="Details")

        self.assertEqual([i["number"] for i in issues], [1])
        self.assertEqual([i["number"] for i in all_items], [1, 2])
        self.assertEqual(created["number"], 3)

    async def test_pull_requests_read_and_create(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET" and request.url.path == "/repos/octocat/demo/pulls":
                return httpx.Response(200, json=[{"number": 10, "title": "Add client"}])
            if request.method == "GET" and request.url.path == "/repos/octocat/demo/pulls/10/files":
                return httpx.Response(200, json=[{"filename": "src/github_client.py"}])
            if request.method == "POST" and request.url.path == "/repos/octocat/demo/pulls":
                body = json.loads(request.content.decode("utf-8"))
                return httpx.Response(201, json={"number": 11, **body})
            return httpx.Response(404, json={"message": "Not Found"})

        async with self._make_client(handler) as client:
            prs = await client.list_pull_requests("octocat", "demo")
            files = await client.get_pull_request_files("octocat", "demo", 10)
            pr = await client.create_pull_request(
                "octocat",
                "demo",
                "New PR",
                head="feat/github",
                base="main",
                draft=True,
            )

        self.assertEqual(prs[0]["number"], 10)
        self.assertEqual(files[0]["filename"], "src/github_client.py")
        self.assertEqual(pr["number"], 11)
        self.assertTrue(pr["draft"])

    async def test_auth_and_error_mapping(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/repos/octocat/missing":
                return httpx.Response(404, json={"message": "Not Found"})
            if request.url.path == "/repos/octocat/limited":
                return httpx.Response(
                    403,
                    headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"},
                    json={"message": "API rate limit exceeded"},
                )
            return httpx.Response(401, json={"message": "Bad credentials"})

        unauth_client = self._make_client(handler, token=None)
        async with unauth_client:
            with self.assertRaises(GitHubAuthError):
                await unauth_client.create_issue("octocat", "demo", "Needs auth")
            with self.assertRaises(GitHubNotFoundError):
                await unauth_client.get_repo("octocat", "missing")
            with self.assertRaises(GitHubRateLimitError) as rate_ctx:
                await unauth_client.get_repo("octocat", "limited")
            self.assertEqual(rate_ctx.exception.reset_at, "1700000000")

        bad_token_client = self._make_client(handler, token="bad")
        async with bad_token_client:
            with self.assertRaises(GitHubAuthError):
                await bad_token_client.get_authenticated_user()
            with self.assertRaises(GitHubAPIError):
                await bad_token_client.get_authenticated_user()


if __name__ == "__main__":
    unittest.main()
