<div align="center">

# AI Coding Assistant with MCP

**A terminal-based, MCP-powered AI Coding Assistant built from scratch in 10 days.**

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/Protocol-MCP-000000?style=for-the-badge)](https://modelcontextprotocol.io/)
[![Groq](https://img.shields.io/badge/LLM-Groq%20API-F55036?style=for-the-badge)](https://groq.com/)
[![uv](https://img.shields.io/badge/Package%20Manager-uv-DE5FE9?style=for-the-badge)](https://docs.astral.sh/uv/)
[![Status](https://img.shields.io/badge/Status-10--Day%20Build%20In%20Progress-2EA44F?style=for-the-badge)](#10-day-build-journey)

*Inspects scoped codebases, searches source files, diagnoses Python tracebacks, and proposes diff-previewed edits with explicit developer approval.*

</div>

---

## Overview

**AI Coding Assistant with MCP** is a hands-on engineering project designed to understand and implement the **Model Context Protocol (MCP)** from the ground up.

Instead of letting an LLM hallucinate file contents or blindly overwrite code, this assistant separates intelligence from execution:
- **The LLM (Groq)** handles reasoning, code explanation, and debugging.
- **The Python Client** manages the bounded agent loop, validates arguments, and enforces human approval.
- **The MCP Server** exposes strictly scoped, read/search/propose-edit tools for a chosen project directory.

### What This Project Is — and Is Not
- **Is:** A clean, transparent, terminal-based AI developer tool built incrementally to master MCP architecture, tool calling, and safe agent design.
- **Is Not:** An unrestricted autonomous agent that silently modifies files or executes arbitrary shell commands.

---

## System Architecture

```text
Developer (Terminal / CLI)
          │
          ▼
┌────────────────────────────┐
│      Python AI Client      │ ◄──────────────► LLM API (Groq)
│  (Bounded Agent Loop &     │   Tool Schemas &
│   Human Approval Gate)     │   Tool Calls
└─────────────┬──────────────┘
              │
              │  Model Context Protocol (MCP)
              ▼
┌────────────────────────────┐
│         MCP Server         │
│  ├── list_project_files    │
│  ├── read_source_file      │
│  ├── search_code           │
│  ├── inspect_error         │
│  └── propose_edit          │
└─────────────┬──────────────┘
              │
              ▼
   Scoped Project Directory
   (Sandboxed Root — No Escape)


# Author -- Krishna_Great