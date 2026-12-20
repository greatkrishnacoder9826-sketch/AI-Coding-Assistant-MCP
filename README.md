# AI Coding Assistant with MCP

A terminal-based AI Coding Assistant built from scratch using **Python**, the **Model Context Protocol (MCP)**, and the **Groq API**. 

Instead of blindly guessing or modifying code, this assistant uses MCP tools to inspect a scoped project directory, search source files, explain code, diagnose Python tracebacks, and propose safe, diff-previewed edits that require explicit developer approval.

---

## Architecture

```text
Developer
   │
   ▼
Terminal / CLI
   │
   ▼
Python AI Client ◄──────► LLM API (Groq)
   │
   │ MCP Protocol
   ▼
MCP Server
   ├── Tool: list_project_files
   ├── Tool: read_source_file
   ├── Tool: search_code
   ├── Tool: inspect_error
   └── Tool: propose_edit
   │
   ▼
Scoped Project Directory