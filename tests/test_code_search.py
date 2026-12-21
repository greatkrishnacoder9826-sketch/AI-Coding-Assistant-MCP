"""Unit tests for ai_coding_assistant_mcp.code_search."""

from __future__ import annotations

import base64
import unittest

import httpx

from ai_coding_assistant_mcp.code_search import (
    format_search_results,
    search_code_in_repo,
)
from ai_coding_assistant_mcp.github_client import (
    GitHubClient,
    GitHubValidationError,
)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class CodeSearchTests(unittest.IsolatedAsyncioTestCase):
    """Tests for search_code_in_repo using httpx.MockTransport."""

    def _make_client(self, files: dict[str, str | bytes], tree_extras: list[dict] | None = None) -> GitHubClient:
        tree_items = []
        for path, content in files.items():
            raw = content.encode("utf-8") if isinstance(content, str) else content
            tree_items.append({"path": path, "type": "blob", "size": len(raw)})
        if tree_extras:
            tree_items.extend(tree_extras)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/repos/octocat/demo/git/trees/HEAD":
                return httpx.Response(200, json={"tree": tree_items, "truncated": False})

            prefix = "/repos/octocat/demo/contents/"
            if request.url.path.startswith(prefix):
                rel_path = request.url.path[len(prefix) :]
                if rel_path in files:
                    raw = files[rel_path]
                    encoded = (
                        _b64(raw)
                        if isinstance(raw, str)
                        else base64.b64encode(raw).decode("ascii")
                    )
                    size = len(raw.encode("utf-8")) if isinstance(raw, str) else len(raw)
                    return httpx.Response(
                        200,
                        json={
                            "name": rel_path.rsplit("/", 1)[-1],
                            "path": rel_path,
                            "type": "file",
                            "size": size,
                            "sha": "abc123",
                            "encoding": "base64",
                            "content": encoded,
                        },
                    )
            return httpx.Response(404, json={"message": "Not Found"})

        return GitHubClient(
            token="test-token",
            load_env=False,
            transport=httpx.MockTransport(handler),
        )

    async def test_search_finds_matches_and_skips_ignored_dirs_and_binary_exts(self) -> None:
        files: dict[str, str | bytes] = {
            "src/auth.py": "def login_user(user, pw):\n    return True\n",
            "tests/test_auth.py": "def test_login_user():\n    assert login_user('a', 'b')\n",
            ".venv/lib/site.py": "def login_user(): pass\n",
            "src/__pycache__/auth.cpython-312.pyc": b"\x00\x01login_user",
            "assets/logo.png": b"\x89PNGlogin_user",
            "README.md": "Call LOGIN_USER for authentication.\n",
        }

        async with self._make_client(files) as client:
            ci_matches = await search_code_in_repo(client, "octocat", "demo", "login_user")
            cs_matches = await search_code_in_repo(
                client,
                "octocat",
                "demo",
                "login_user",
                case_sensitive=True,
            )

        self.assertEqual(
            [(m["path"], m["line_number"]) for m in ci_matches],
            [
                ("src/auth.py", 1),
                ("tests/test_auth.py", 1),
                ("tests/test_auth.py", 2),
                ("README.md", 1),
            ],
        )
        self.assertEqual(
            [(m["path"], m["line_number"]) for m in cs_matches],
            [
                ("src/auth.py", 1),
                ("tests/test_auth.py", 1),
                ("tests/test_auth.py", 2),
            ],
        )

    async def test_search_respects_max_results_and_skips_invalid_utf8(self) -> None:
        files: dict[str, str | bytes] = {
            "bad.py": b"\xff\xfe\x00login_user",
            "a.py": "login_user()\nlogin_user()\n",
            "b.py": "login_user()\n",
        }

        async with self._make_client(files) as client:
            matches = await search_code_in_repo(
                client,
                "octocat",
                "demo",
                "login_user",
                max_results=2,
            )

        self.assertEqual(len(matches), 2)
        self.assertEqual(matches[0]["path"], "a.py")
        self.assertEqual(matches[1]["path"], "a.py")

    async def test_search_validation_and_empty_results(self) -> None:
        files = {"app.py": "print('hello')\n"}
        async with self._make_client(files) as client:
            with self.assertRaises(GitHubValidationError):
                await search_code_in_repo(client, "octocat", "demo", "   ")
            with self.assertRaises(GitHubValidationError):
                await search_code_in_repo(client, "octocat", "demo", "hello", max_results=0)

            no_matches = await search_code_in_repo(client, "octocat", "demo", "nonexistent")

        self.assertEqual(no_matches, [])
        self.assertIn("No matches found.", format_search_results("nonexistent", no_matches))


if __name__ == "__main__":
    unittest.main()
