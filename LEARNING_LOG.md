# Learning Log — AI Coding Assistant with MCP (`RepoX`)

## Days 1–9 Summary
- **Days 1–3 (GitHub Client & Code Search):** Built an async `GitHubClient` using `httpx.AsyncClient` and `search_code_in_repo` with directory filtering (`.git`, `.venv`, `__pycache__`), extension allowlists, and `max_bytes` / `max_results` limits.
- **Day 4 (MCP Server):** Exposed `list_repo_files`, `read_repo_file`, `search_repo_code`, and `repo://{owner}/{repo}/overview` using `mcp` v2.x `MCPServer`, verified directly over `stdio_client` + `ClientSession`.
- **Days 5–6 (Groq LLM & Bounded Agent Loop):** Added `GroqLLMClient` (`chat`, `chat_with_tools`, `explain_code`) and `CodingAgent` with MCP-to-Groq schema conversion, tool allowlisting, JSON argument validation, and `max_rounds` bounds.
- **Day 7 (Debugging Support):** Added pure-Python traceback parsing (`parse_traceback`), `extract_code_window`, `build_debug_prompt`, and the `inspect_error` MCP tool.
- **Day 8 (Safe Edits & PR Gate):** Added `create_branch` and `update_file_content` to `GitHubClient`, `EditProposal` + unified diff + SHA-mismatch concurrency check in `safe_edits.py`, and read-only `propose_edit` in `mcp_server.py`.
- **Day 9 (Memory & Prompts):** Added turn-atomic `ConversationMemory` (preserving `assistant(tool_calls)` + `tool` pairing), `load_repo_context()`, `@mcp.prompt()` templates, and the interactive CLI REPL.

---

## Day 10 — End-to-End Integration, Security Audit, RepoX UI & Portfolio Demo

### What I learned
- **Biggest architectural lesson:** Keep core business logic in ordinary, testable Python modules (`github_client.py`, `code_search.py`, `debugging.py`, `safe_edits.py`) and keep `mcp_server.py` as a thin validation/error-handling wrapper. Pairing that with a bounded agent loop (`max_rounds=6`), turn-atomic memory (`ConversationMemory`), and a read-only `propose_edit` -> `y/n` approval gate prevents both infinite loops and silent repo mutations.
- End-to-end integration tests with an in-process MCP adapter + `httpx.MockTransport` let you test every failure path (missing keys, `429` rate limits, `../../.env` traversal, unapproved edits, SHA collisions) deterministically in seconds.

### What I built
- Full CLI workflow wiring in `src/ai_coding_assistant_mcp/main.py` (`/fix`, `/propose`, multi-line `/debug`, `/review`, `/refresh`, `/clear`, `/help`, `/exit`, startup credential checks).
- Integration & error-path test suite in `tests/test_integration.py` (43 total tests across the project).
- `.env.example` placeholder template and secret-tracking audit (`git ls-files .env`).
- **RepoX** interactive glassmorphic Web UI (`src/ai_coding_assistant_mcp/web_app.py` + `static/`).
- Repeatable portfolio demo script in `scripts/demo_portfolio.py`.

### What I tested
- `unittest discover -s tests -v`: all 43 unit, integration, and web UI tests pass.
- `git ls-files .env` and `git check-ignore -v .env`: verified `.env` is untracked and ignored.
- Live end-to-end runs on `Krishna19960/test-buggy-repo`: multi-turn search + follow-up, `/debug` traceback diagnosis, and safe-edit rejection (`n`) followed by approval (`y`) opening real GitHub Pull Requests.

### Errors I encountered & how I fixed them
1. **MCP SDK v2.4.0 API differences (`FastMCP` -> `MCPServer` & `input_schema`):**
   - `mcp.server.fastmcp` was renamed to `mcp.server.mcpserver.MCPServer`, and `types.Tool` uses `input_schema` instead of `inputSchema`. Fixed `_get_tool_input_schema()` in `agent.py` to support both, eliminating rejected tool arguments on the first LLM round.
2. **Deprecated Groq model (`404` on `llama-3.3-70b-versatile`):**
   - Queried `client.models.list()` to confirm active models and updated `DEFAULT_GROQ_MODEL` to `"openai/gpt-oss-120b"` plus surfaced API error details in `LLMAPIError`.
3. **GitHub `422 Reference already exists` on repeated PR proposals:**
   - Added a `secrets.token_hex(3)` suffix to auto-generated branch names (`fix/<slug>-<sha>-<hex>`) in `safe_edits.py` so every proposal gets a unique branch.
4. **Module import shadowing (`__init__.py` vs `main.py`):**
   - Eagerly importing `main` in `__init__.py` triggered a `runpy` `RuntimeWarning` when running `python -m ai_coding_assistant_mcp.main`. Fixed by lazily importing `cli_main` inside `__init__.py:main()`.

### What I can explain without notes
- How MCP separates tool discovery (`list_tools`) and execution (`call_tool`) from LLM reasoning (`chat_with_tools`).
- Why `ConversationMemory` drops whole turns instead of slicing individual messages (to keep `tool_call_id` pairs valid).
- How `safe_edits.py` prevents concurrent overwrites (`original_sha` re-check) and unauthorized writes (`approved=True` gate + branch-based PRs).

### Questions for the next session
- Adding streaming responses (SSE/WebSocket) to the RepoX Web UI and CLI.
- Adding support for multi-file PR proposals and pytest/linter verification hooks on cloned sandboxes.
