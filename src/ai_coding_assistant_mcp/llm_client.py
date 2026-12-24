"""Groq LLM client for code explanation and assistant chat."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any

import groq
import httpx
from dotenv import load_dotenv

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_CODE_CHARS = 12_000

STRICT_CODE_EXPLAIN_SYSTEM_PROMPT = """You are a careful Python coding assistant.
Answer ONLY using the supplied file path and source code excerpt.
Rules:
1. Do NOT invent behavior, functions, imports, or files that are not present in the supplied code.
2. If something cannot be confirmed from the supplied excerpt (including if the snippet was truncated), explicitly say it cannot be determined from the provided code.
3. Distinguish confirmed facts in the code from any hypotheses or edge-case risks.
4. Format your response clearly with these sections:
   - Summary
   - Inputs & Outputs
   - Bugs / Risks Found
   - Verification Needed"""


class LLMClientError(Exception):
    """Base exception for Groq LLM client failures."""


class LLMConfigError(LLMClientError):
    """Raised when required LLM configuration (such as GROQ_API_KEY) is missing or invalid."""


class LLMAPIError(LLMClientError):
    """Raised when the Groq API call fails or returns an invalid response."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _bound_code_excerpt(code: str, max_chars: int) -> tuple[str, bool]:
    """Truncate a code snippet cleanly to ``max_chars`` characters."""
    if len(code) <= max_chars:
        return code, False
    truncated = code[:max_chars].rstrip()
    notice = f"\n\n# ... [truncated: showing first {max_chars} of {len(code)} characters]"
    return truncated + notice, True


class GroqLLMClient:
    """Thin, safe wrapper around the Groq Chat Completions API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_GROQ_MODEL,
        *,
        load_env: bool = True,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: Any | None = None,
    ) -> None:
        """Initialize the Groq client.

        Loads ``GROQ_API_KEY`` from ``.env`` / environment when ``api_key`` is omitted.
        Raises ``LLMConfigError`` if no API key is available.
        """
        if api_key is None and load_env:
            load_dotenv()

        resolved_key = api_key if api_key is not None else os.getenv("GROQ_API_KEY")
        cleaned_key = resolved_key.strip() if resolved_key and resolved_key.strip() else None
        if not cleaned_key:
            raise LLMConfigError(
                "GROQ_API_KEY is missing. Set GROQ_API_KEY in your environment or .env file."
            )

        cleaned_model = model.strip()
        if not cleaned_model:
            raise LLMConfigError("model must not be empty.")

        self._api_key = cleaned_key
        self.model = cleaned_model
        self._client = (
            client
            if client is not None
            else groq.Groq(api_key=self._api_key, timeout=timeout)
        )

    def __repr__(self) -> str:
        return f"GroqLLMClient(model={self.model!r}, api_key='***')"

    def _validate_chat_params(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        temperature: float,
        max_tokens: int,
    ) -> None:
        if not messages:
            raise LLMConfigError("messages must not be empty.")
        if isinstance(max_tokens, bool) or max_tokens < 1:
            raise LLMConfigError("max_tokens must be a positive integer.")
        if temperature < 0.0 or temperature > 2.0:
            raise LLMConfigError("temperature must be between 0.0 and 2.0.")

    def _create_completion(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: str | Mapping[str, Any] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> Any:
        self._validate_chat_params(messages, temperature=temperature, max_tokens=max_tokens)

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [dict(msg) for msg in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = [dict(tool) for tool in tools]
            if tool_choice is not None:
                kwargs["tool_choice"] = tool_choice

        try:
            return self._client.chat.completions.create(**kwargs)
        except groq.AuthenticationError as exc:
            raise LLMAPIError(
                "Groq authentication failed. Verify your GROQ_API_KEY.",
                status_code=getattr(exc, "status_code", 401),
            ) from exc
        except groq.RateLimitError as exc:
            raise LLMAPIError(
                "Groq API rate limit exceeded. Please retry later.",
                status_code=getattr(exc, "status_code", 429),
            ) from exc
        except groq.APITimeoutError as exc:
            raise LLMAPIError("Groq API request timed out.") from exc
        except groq.APIConnectionError as exc:
            raise LLMAPIError("Unable to reach Groq API (network connection error).") from exc
        except groq.APIStatusError as exc:
            status = getattr(exc, "status_code", None)
            detail = ""
            body = getattr(exc, "body", None)
            if isinstance(body, dict):
                err_obj = body.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = f" {err_obj['message']}"
            raise LLMAPIError(
                f"Groq API returned an error (HTTP {status}).{detail}",
                status_code=status,
            ) from exc
        except (groq.GroqError, httpx.HTTPError) as exc:
            raise LLMAPIError(f"Groq API request failed: {exc}") from exc

    def chat_with_tools(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: str | Mapping[str, Any] = "auto",
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> dict[str, Any]:
        """Call Groq Chat Completions with optional tool definitions.

        Returns a normalized assistant message dict containing ``role``,
        ``content`` (str or None), and ``tool_calls`` (list of dicts).
        """
        response = self._create_completion(
            messages,
            tools=tools,
            tool_choice=tool_choice if tools else None,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        choices = getattr(response, "choices", None) or []
        if not choices:
            raise LLMAPIError("Groq API returned no completion choices.")

        message = getattr(choices[0], "message", None)
        if message is None:
            raise LLMAPIError("Groq API returned a choice with no message.")

        raw_content = getattr(message, "content", None)
        content = raw_content.strip() if isinstance(raw_content, str) and raw_content.strip() else None

        raw_tool_calls = getattr(message, "tool_calls", None) or []
        normalized_calls: list[dict[str, Any]] = []
        for idx, tc in enumerate(raw_tool_calls):
            tc_id = getattr(tc, "id", None) or f"call_{idx}"
            tc_type = getattr(tc, "type", None) or "function"
            fn = getattr(tc, "function", None)
            fn_name = getattr(fn, "name", "") if fn is not None else ""
            fn_args = getattr(fn, "arguments", "{}") if fn is not None else "{}"
            normalized_calls.append(
                {
                    "id": str(tc_id),
                    "type": str(tc_type),
                    "function": {
                        "name": str(fn_name),
                        "arguments": fn_args if isinstance(fn_args, str) else str(fn_args),
                    },
                }
            )

        if content is None and not normalized_calls:
            raise LLMAPIError("Groq API returned an empty response.")

        return {
            "role": "assistant",
            "content": content,
            "tool_calls": normalized_calls,
        }

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> str:
        """Send chat messages to the Groq API and return the assistant reply text."""
        reply = self.chat_with_tools(
            messages,
            tools=None,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        content = reply.get("content")
        if not isinstance(content, str) or not content.strip():
            raise LLMAPIError("Groq API returned an empty response.")
        return content

    def explain_code(
        self,
        file_path: str,
        code: str,
        question: str,
        *,
        max_code_chars: int = DEFAULT_MAX_CODE_CHARS,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> str:
        """Explain a bounded code excerpt strictly from the supplied source code."""
        cleaned_path = file_path.strip()
        cleaned_question = question.strip()
        if not cleaned_path:
            raise LLMConfigError("file_path must not be empty.")
        if not cleaned_question:
            raise LLMConfigError("question must not be empty.")
        if isinstance(max_code_chars, bool) or max_code_chars < 1:
            raise LLMConfigError("max_code_chars must be a positive integer.")

        bounded_code, was_truncated = _bound_code_excerpt(code, max_code_chars)
        truncation_note = (
            f"Note: Code was truncated to {max_code_chars} characters.\n"
            if was_truncated
            else ""
        )
        code_block = bounded_code if bounded_code.strip() else "# <empty file>"

        user_prompt = (
            f"File path: {cleaned_path}\n"
            f"{truncation_note}"
            f"Question: {cleaned_question}\n\n"
            f"Source code:\n```text\n{code_block}\n```"
        )

        messages = [
            {"role": "system", "content": STRICT_CODE_EXPLAIN_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
        return self.chat(messages, temperature=temperature, max_tokens=max_tokens)
