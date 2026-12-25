---
title: RepoX
emoji: 🔥
colorFrom: red
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
---

<div align="center">

# RepoX — AI Coding Assistant with MCP

**A GitHub-connected, MCP-powered AI Coding Assistant & Glassmorphic Web UI (`RepoX`), built in 10 days.**

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/Protocol-MCP%202.x-000000?style=for-the-badge)](https://modelcontextprotocol.io/)
[![Groq](https://img.shields.io/badge/LLM-Groq%20API-F55036?style=for-the-badge)](https://groq.com/)
[![uv](https://img.shields.io/badge/Package%20Manager-uv-DE5FE9?style=for-the-badge)](https://docs.astral.sh/uv/)
[![Status](https://img.shields.io/badge/Status-10--Day%20Build%20Complete-00C853?style=for-the-badge)](#10-day-build-roadmap)

*Inspects scoped GitHub repositories, searches source code, diagnoses Python tracebacks, and proposes diff-previewed edits with explicit human approval before opening Pull Requests.*

</div>

---

## Overview

**RepoX (AI Coding Assistant with MCP)** separates **reasoning** from **execution** using the **Model Context Protocol (MCP)**:
- **The LLM (Groq)** handles reasoning, code explanation, bug diagnosis, and edit proposals.
- **The Python Client (`CodingAgent`)** manages the bounded tool-calling loop, turn-atomic session memory, argument validation, and human approval gates.
- **The MCP Server (`MCPServer`)** exposes strictly scoped GitHub inspection, debugging, and read-only edit-proposal tools, resources, and prompts.
- **Two Interfaces:** An interactive **Terminal CLI REPL** (`ai_coding_assistant_mcp.main`) and the **RepoX Web UI** (`ai_coding_assistant_mcp.web_app`) built with Starlette, HTML, CSS, and JS.

---

## System Architecture

```text
Developer (Terminal CLI or RepoX Web UI)
          │
          ▼
┌──────────────────────────────────────┐
│      Python Client (CodingAgent)     │ ◄──────────────► LLM API (Groq)
│  ├── Bounded Agent Loop (max_rounds) │   Tool Schemas &
│  ├── ConversationMemory (max_turns)  │   Tool Calls
│  └── Human Approval Gate (y/n PR)    │
└──────────────────┬───────────────────┘
                   │  Model Context Protocol (MCP)
                   ▼
┌──────────────────────────────────────┐
│        MCP Server (mcp_server.py)    │
│  Tools:                              │
│  ├── list_repo_files                 │
│  ├── read_repo_file                  │
│  ├── search_repo_code                │
│  ├── inspect_error                   │
│  └── propose_edit (read-only)        │
│  Resource:                           │
│  └── repo://{owner}/{repo}/overview  │
│  Prompts:                            │
│  ├── code_review_prompt              │
│  └── debug_error_prompt              │
└──────────────────┬───────────────────┘
                   │
                   ▼
   Async GitHub REST Client (GitHubClient)
   (Path/Size/SHA Guards — Explicit PR Gate)
```

---

## 10-Day Build Roadmap

> **Architecture Note:** Instead of local filesystem-only scanning from the initial blueprint, the project was extended to inspect live GitHub repositories via an async `GitHubClient` (`httpx.AsyncClient`) + MCP tools, resources, and prompts.

- [x] **Day 1:** Project setup with `uv`, package structure, and async repository directory listing (`list_directory`).
- [x] **Day 2:** Safe UTF-8 file reading (`get_file_content`) with path-traversal, binary, and `max_bytes` limits.
- [x] **Day 3:** Repo-wide code search (`search_code_in_repo`) skipping `.git`, `.venv`, `__pycache__`, and binary extensions.
- [x] **Day 4:** MCP server (`mcp_server.py` using `mcp>=2.4.0` `MCPServer`) exposing tools + `repo://{owner}/{repo}/overview` resource.
- [x] **Day 5:** Groq LLM client (`llm_client.py`) with `.env` secret loading, masked `__repr__`, and bounded `explain_code()`.
- [x] **Day 6:** Tool calling (`chat_with_tools`) + bounded agent loop (`agent.py`) with allowlist and JSON schema validation.
- [x] **Day 7:** Error debugging (`debugging.py`) + `inspect_error` MCP tool for tracebacks and 5-section diagnosis.
- [x] **Day 8:** Safe code-change proposals (`safe_edits.py`) + `propose_edit` MCP tool + `y/n` approval gate -> branch, commit, and PR.
- [x] **Day 9:** Turn-atomic `ConversationMemory`, repo overview context loading, and reusable `@mcp.prompt()` templates.
- [x] **Day 10:** End-to-end integration tests, `.env.example` secret audit, CLI workflow wiring, **RepoX** Web UI, and portfolio demo.

---

## Setup & Running

### 1. Install Dependencies
```powershell
uv sync
```

### 2. Configure Secrets
Copy `.env.example` to `.env` and fill in your tokens (`.env` is ignored by `.gitignore`):
```env
GITHUB_TOKEN=github_pat_your_token_here
GITHUB_USERNAME=your_github_username
GROQ_API_KEY=gsk_your_groq_api_key_here
```

### 3. Run the Interactive Terminal CLI
```powershell
# Using uv
uv run ai-coding-assistant-mcp Krishna19960/test-buggy-repo

# Or directly from .venv
.venv\Scripts\python.exe -m ai_coding_assistant_mcp.main Krishna19960/test-buggy-repo
```

#### CLI Slash Commands
| Command | Action |
|---|---|
| `/fix <path> [task]` | Ask agent to propose a fix, preview unified diff, and open PR on `y` (`n` cancels) |
| `/propose <path> [task]` | Alias for `/fix` |
| `/debug` | Paste a multi-line Python traceback (finish with blank line or `END`) for 5-section diagnosis |
| `/review <path>` | Trigger explicit MCP `code_review_prompt` on a file |
| `/refresh` | Reload `repo://{owner}/{repo}/overview` context from MCP |
| `/clear` | Clear session conversation history while keeping repo context |
| `/help` | Show active repository and all available commands |
| `/exit` | Exit the CLI cleanly |

### 4. Run the RepoX Web UI
```powershell
.venv\Scripts\python.exe -m ai_coding_assistant_mcp.web_app
```
Then open `http://127.0.0.1:8000` in your browser.

### 5. Deploy Free on Hugging Face Spaces (Docker)
1. Create a new Space on Hugging Face (`SDK: Docker`, `Blank`).
2. Add Secrets in Space **Settings → Variables and secrets**:
   - `GROQ_API_KEY`
   - `GITHUB_TOKEN` (Fine-Grained PAT scoped strictly to your demo repo)
   - `REPOX_PR_PASSCODE` *(recommended for public Spaces so visitors cannot open PRs without your passcode)*
3. Push this repository to your Hugging Face Space remote (`Dockerfile` + `README.md` YAML metadata are already configured for port `7860`).

### 6. Run Tests & Portfolio Demo
```powershell
# Run all unit, integration, and web UI tests (offline mocked)
.venv\Scripts\python.exe -m unittest discover -s tests -v

# Run the repeatable live portfolio demo against Krishna19960/test-buggy-repo
.venv\Scripts\python.exe scripts\demo_portfolio.py
```

---

## MCP Capabilities Reference (`mcp_server.py`)

| Kind | Name / URI | Purpose |
|---|---|---|
| Tool | `list_repo_files(owner, repo, path="")` | List files and directories inside a GitHub repo path |
| Tool | `read_repo_file(owner, repo, path)` | Read UTF-8 file content (bounded by `max_bytes`, rejects `..`) |
| Tool | `search_repo_code(owner, repo, query, case_sensitive=False)` | Search code across allowed text/code files with line numbers |
| Tool | `inspect_error(owner, repo, traceback_text)` | Parse traceback frames and fetch source context windows |
| Tool | `propose_edit(owner, repo, path, proposed_content, summary="")` | Read-only unified diff proposal (never writes or commits) |
| Resource | `repo://{owner}/{repo}/overview` | Compact metadata and branch summary for the repository |
| Prompt | `code_review_prompt(owner, repo, path)` | Reusable instructions when user explicitly requests a code review |
| Prompt | `debug_error_prompt(owner, repo, traceback_text="")` | Reusable 5-section debugging instructions for `/debug` |

---

## Limitations & Security Measures

- **Secret Protection:** Tokens live only in local `.env` (never tracked in Git; verified via `git ls-files .env`). `GitHubClient.__repr__` and `GroqLLMClient.__repr__` mask credentials.
- **Scoped Access & Path Validation:** File operations validate owner/repo/path segments, block `../` traversal, reject binary/oversized files (`DEFAULT_MAX_FILE_BYTES = 1_000_000`), and skip `.git`, `.venv`, `__pycache__`, and `node_modules`.
- **Safe-Edit Human Gate:** `propose_edit` is strictly read-only. Writing requires `approved=True`, re-verifies the file's blob `sha` (`ConcurrentEditError` on mismatch), creates a unique `fix/<slug>-<sha>-<hex>` branch, commits, and opens a Pull Request instead of pushing to `main`.
- **Bounded Execution & Known Limitations:**
  - `ConversationMemory` holds session-only history (`max_turns=6`); memory is not persisted across restarts.
  - `CodingAgent` caps tool loops at `max_rounds=6`, and `search_code_in_repo` caps scanned files (`max_files=100`) and matches (`max_results=50`).
  - Subject to GitHub REST API and Groq API rate limits; does not execute arbitrary shell commands or run repository code.

---

# Author -- Krishna_Great
