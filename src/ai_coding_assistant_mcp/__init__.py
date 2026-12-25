"""AI Coding Assistant MCP package."""

from __future__ import annotations


def main() -> int:
    """Entry point for the ``ai-coding-assistant-mcp`` CLI script."""
    from ai_coding_assistant_mcp.main import main as cli_main

    return cli_main()


__all__ = ["main"]
