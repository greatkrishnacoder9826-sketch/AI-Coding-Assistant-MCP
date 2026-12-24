"""Unit tests for ai_coding_assistant_mcp.llm_client."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import groq
import httpx

from ai_coding_assistant_mcp.llm_client import (
    DEFAULT_GROQ_MODEL,
    GroqLLMClient,
    LLMAPIError,
    LLMConfigError,
    STRICT_CODE_EXPLAIN_SYSTEM_PROMPT,
)


def _mock_groq_response(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))]
    )


class GroqLLMClientTests(unittest.TestCase):
    """Offline tests for GroqLLMClient config, safety, prompt grounding, and error handling."""

    def test_missing_api_key_raises_config_error(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(LLMConfigError) as ctx:
                GroqLLMClient(api_key=None, load_env=False)
        self.assertIn("GROQ_API_KEY", str(ctx.exception))

    def test_repr_hides_api_key(self) -> None:
        secret = "gsk_super_secret_test_key_12345"
        client = GroqLLMClient(api_key=secret, load_env=False, client=MagicMock())
        rendered = repr(client)
        self.assertNotIn(secret, rendered)
        self.assertNotIn("gsk_", rendered)
        self.assertIn(DEFAULT_GROQ_MODEL, rendered)
        self.assertIn("***", rendered)

    def test_explain_code_uses_strict_prompt_and_bounds_large_code(self) -> None:
        mock_sdk = MagicMock()
        mock_sdk.chat.completions.create.return_value = _mock_groq_response(
            "Summary\n- Adds two integers.\n\nInputs & Outputs\n- Inputs: none\n\nBugs / Risks Found\n- None\n\nVerification Needed\n- Run tests."
        )

        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=mock_sdk)
        huge_code = "x = 1\n" * 500
        reply = llm.explain_code(
            "app.py",
            huge_code,
            "Explain this code.",
            max_code_chars=120,
        )

        self.assertIn("Summary", reply)
        mock_sdk.chat.completions.create.assert_called_once()
        call_kwargs = mock_sdk.chat.completions.create.call_args.kwargs
        sent_messages = call_kwargs["messages"]

        self.assertEqual(sent_messages[0]["role"], "system")
        self.assertEqual(sent_messages[0]["content"], STRICT_CODE_EXPLAIN_SYSTEM_PROMPT)
        self.assertIn("File path: app.py", sent_messages[1]["content"])
        self.assertIn("[truncated: showing first 120 of", sent_messages[1]["content"])

    def test_api_errors_raise_clean_llm_api_error(self) -> None:
        mock_sdk = MagicMock()
        dummy_request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

        mock_sdk.chat.completions.create.side_effect = groq.APIConnectionError(
            request=dummy_request
        )
        llm = GroqLLMClient(api_key="gsk_test_secret", load_env=False, client=mock_sdk)

        with self.assertRaises(LLMAPIError) as conn_ctx:
            llm.chat([{"role": "user", "content": "Hello"}])
        self.assertIn("network connection error", str(conn_ctx.exception).lower())
        self.assertNotIn("gsk_test_secret", str(conn_ctx.exception))

        auth_resp = httpx.Response(401, request=dummy_request)
        mock_sdk.chat.completions.create.side_effect = groq.AuthenticationError(
            message="Invalid API Key",
            response=auth_resp,
            body=None,
        )
        with self.assertRaises(LLMAPIError) as auth_ctx:
            llm.chat([{"role": "user", "content": "Hello"}])
        self.assertEqual(auth_ctx.exception.status_code, 401)

        mock_sdk.chat.completions.create.side_effect = None
        mock_sdk.chat.completions.create.return_value = SimpleNamespace(choices=[])
        with self.assertRaises(LLMAPIError):
            llm.chat([{"role": "user", "content": "Hello"}])


if __name__ == "__main__":
    unittest.main()
