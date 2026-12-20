# AI Coding Assistant with MCP
## A 10-Day, Hands-On Learning & Development Blueprint

**Project type:** AI developer tool  
**Core technologies:** Python, Model Context Protocol (MCP), Groq API, Git, `uv`  
**Environment:** Windows 11 + VS Code  
**Learning approach:** Build it yourself, one concept at a time  
**Estimated schedule:** 10 focused learning days; extend a day whenever a concept needs more practice

---

## 1. Project Overview

### What are we building?

We will build an AI Coding Assistant that can inspect a selected software project, search its source code, explain relevant code, help diagnose Python errors, and propose changes for the developer to review.

The assistant will use an LLM for language understanding and MCP (Model Context Protocol) to expose project capabilities through clearly defined tools and resources.

### The intended final experience

A developer could ask questions such as:

- “List the Python files in this project.”
- “Where is `login_user()` defined?”
- “Explain how this function works.”
- “Here is a traceback. What is the likely cause?”
- “Suggest a fix for this function.”
- “Show me the proposed changes before applying them.”

The assistant should gather relevant context using tools instead of pretending it has already inspected files. Any file modification must be previewed and explicitly approved.

### What this project is—and is not

This is a learning project, not a production-grade autonomous coding agent. The first version will be a terminal application. We will add complexity only after the underlying concepts work and are understood.

### Learning outcomes

By the end, you should be able to explain and demonstrate:

1. How to organize a Python project and manage dependencies.
2. How to read and search source files safely.
3. What an MCP server, client, tool, resource, and prompt do.
4. How an LLM uses tool calling to request an action.
5. How the application executes a requested tool and returns its result to the LLM.
6. How to provide relevant code context for explanations and debugging.
7. How to propose, validate, and approve file changes.
8. How to maintain conversation context without sending unlimited history.
9. How to test, document, and publish a project on GitHub.
10. How to identify limitations and security risks in an AI developer tool.

---

## 2. Architecture at a Glance

```text
Developer
   |
   v
Terminal / CLI
   |
   v
Python AI Client <------> LLM API (Groq)
   |
   | MCP protocol
   v
MCP Server
   |
   +---- Tool: list project files
   +---- Tool: read a source file
   +---- Tool: search code
   +---- Tool: inspect an error / related code
   +---- Tool: prepare a proposed edit
   |
   v
Selected project directory
```

**Important distinction:** The LLM does not automatically access the developer's computer. The Python client executes the tools the model requests, and the MCP server provides the allowed operations. We will restrict file operations to a chosen project directory.

### Development stages

- **Days 1–3:** Build and test ordinary Python functions first.
- **Day 4:** Expose those functions through MCP.
- **Days 5–6:** Connect the LLM and implement tool calling.
- **Days 7–9:** Add debugging, safe edits, and conversation context.
- **Day 10:** Test, document, and prepare a portfolio-ready demonstration.

---

## 3. Working Rules

To make this a genuine learning project rather than a copy-and-paste exercise:

- Build only the current day's scope.
- Learn the concept before writing the implementation.
- Write the first attempt yourself, even if it is incomplete.
- Ask for a hint or explanation before requesting a complete solution.
- Run the program after every small change.
- Keep a short `LEARNING_LOG.md` with what you learned, what failed, and what remains unclear.
- Do not proceed just because the code runs: be able to explain the important lines.
- Never commit API keys or `.env` files to Git.
- Use a test directory or sample project before pointing the assistant at an important codebase.
- Do not run model-generated shell commands automatically.

### Suggested daily time budget

| Activity | Approximate time |
|---|---:|
| Understand the concept | 20–30 minutes |
| Implement the day's task | 60–90 minutes |
| Test normal and edge cases | 20–30 minutes |
| Explain/revise what you learned | 10–15 minutes |
| **Total** | **About 2–3 hours** |

These are targets, not deadlines. Take an extra day when needed.

---

# 4. The 10-Day Plan

## Day 1 — Project Setup and Python File-System Basics

### Objective

Create a clean project structure and write a small Python program that can inspect a selected project folder.

### Concepts to learn

- What a project root directory is.
- Absolute paths vs. relative paths.
- `pathlib.Path` and why it is useful.
- Files vs. directories.
- Python entry points and running a script from the terminal.
- Why we should not scan the entire computer.

### What to do

1. Check that Python and `uv` are available in the terminal.
2. Create a new folder for this project.
3. Initialize a Python project using `uv`.
4. Create a source file for the application.
5. Create a small sample project directory containing a few `.py`, `.md`, and `.txt` files.
6. Write a function that lists files in a selected folder.
7. Display file names and extensions.
8. Handle a missing or invalid folder without crashing.

### Suggested starter structure

```text
ai-coding-assistant/
├── pyproject.toml
├── README.md
├── .gitignore
├── LEARNING_LOG.md
├── src/
│   └── coding_assistant/
│       ├── __init__.py
│       └── main.py
└── sample_project/
    ├── app.py
    ├── helpers.py
    └── README.md
```

You may adjust the structure as your understanding grows. Do not create all future modules yet unless they are needed.

### How to approach it

- First, create and inspect the folders manually.
- Then use `Path` to represent a folder in Python.
- Use a directory-iteration method to list its immediate contents.
- Decide how your program should behave when the folder does not exist.
- Test against `sample_project/`, not your whole computer.

### Acceptance checklist

- [ ] Python and `uv` versions display correctly.
- [ ] The project runs from the VS Code terminal.
- [ ] The program lists the sample files.
- [ ] It distinguishes files from directories.
- [ ] A nonexistent folder produces a useful message.
- [ ] You can explain what `Path` represents.

### End-of-day challenge

Add an option to show only `.py` files.

### Common mistakes

- Running the terminal from the wrong directory.
- Confusing the current working directory with the script's directory.
- Assuming every path exists.
- Scanning too broad a directory.

### Deliverable

A working file-listing script and a short learning-log entry.

---

## Day 2 — Read Source Files Safely

### Objective

Make the assistant read a selected source file and return its contents without changing it.

### Concepts to learn

- Opening and reading text files.
- UTF-8 encoding.
- `Path.read_text()`.
- File extensions and basic filtering.
- Exceptions such as `FileNotFoundError` and `PermissionError`.
- Why file size and allowed file types matter.

### What to do

1. Add a function that accepts a file path.
2. Check that the target exists and is a file.
3. Initially allow only selected text/code extensions, such as `.py`, `.md`, and `.txt`.
4. Read the file using UTF-8.
5. Return the content to the caller instead of mixing file logic with printing.
6. Handle missing, unreadable, or unsupported files.
7. Add a reasonable file-size limit.
8. Test with an empty file and a file containing non-English text.

### How to approach it

Separate responsibilities:

- One function validates the requested path and file type.
- Another function reads the file.
- The CLI prints the result.

This separation will make it easier to expose the functions as MCP tools later.

### Acceptance checklist

- [ ] A valid sample file is read correctly.
- [ ] Unicode text displays correctly.
- [ ] Missing files are handled gracefully.
- [ ] Unsupported extensions are rejected.
- [ ] The program does not modify the file.
- [ ] Oversized files are not loaded without a limit.

### End-of-day challenge

Display the selected filename and the number of lines in the file.

### Common mistakes

- Using the wrong encoding.
- Reading binary files as text.
- Printing from every function rather than returning values.
- Forgetting that a file can disappear between validation and reading.

### Deliverable

A reusable, tested file-reading function.

---

## Day 3 — Search Code Across a Project

### Objective

Build a search feature that finds a function, variable, or text fragment across the sample project's source files.

### Concepts to learn

- Iteration and nested loops.
- String matching and case sensitivity.
- Recursively walking directories.
- Line numbers and search-result structures.
- Skipping generated or irrelevant directories.
- Separating search logic from presentation.

### What to do

1. Create a function that accepts a search term and a project root.
2. Walk through allowed source files.
3. Search each line for the requested term.
4. Return the file path, line number, and matching line.
5. Skip folders such as `.git`, `.venv`, and `__pycache__`.
6. Handle empty search terms.
7. Handle unreadable files and unsupported extensions.
8. Test terms that occur multiple times and terms that do not exist.

### Example of the desired result

```text
Search: def login_user

sample_project/auth.py:12
def login_user(username, password):

sample_project/tests/test_auth.py:8
def test_login_user():
```

The actual output will depend on the sample project you create.

### How to approach it

First implement searching in one file. Once it works, extend it to multiple files. This avoids debugging directory traversal and string matching at the same time.

### Acceptance checklist

- [ ] Search finds matching lines in multiple files.
- [ ] Results include a relative path and line number.
- [ ] Empty search terms are rejected.
- [ ] Irrelevant directories are skipped.
- [ ] No-match results are clear.
- [ ] Search does not modify files.

### End-of-day challenge

Add an optional case-insensitive search mode.

### Common mistakes

- Searching `.venv` and generating huge output.
- Returning only the first match when all matches are needed.
- Using absolute paths unnecessarily in displayed results.
- Failing to handle unreadable files.

### Deliverable

A reusable project-wide code-search function.

---

## Day 4 — Turn Python Functions into an MCP Server

### Objective

Expose the tested file-listing, file-reading, and code-search functions through MCP tools.

### Concepts to learn

- What Model Context Protocol (MCP) is.
- MCP server vs. MCP client.
- Tools vs. resources vs. prompts.
- Tool names, descriptions, arguments, and return values.
- Why clear descriptions help an LLM select the right tool.
- Transport and endpoint basics.

### What to do

1. Review the Python functions from Days 1–3.
2. Read the documentation for the installed MCP SDK version.
3. Create a dedicated MCP server module.
4. Register a file-listing tool.
5. Register a file-reading tool.
6. Register a code-search tool.
7. Give every tool a clear description and validate its arguments.
8. Start the server using the transport supported by your installed SDK.
9. Connect an MCP client and list the tools.
10. Call each tool directly before involving an LLM.

### Tool design goals

| Tool | Input | Expected output |
|---|---|---|
| `list_project_files` | Allowed directory or approved root | File paths |
| `read_source_file` | Relative file path | File text or a controlled error |
| `search_code` | Search term | Matching paths, line numbers, and snippets |

Use names and schemas appropriate to the SDK version you install. The table describes the desired behavior, not a promise that every SDK uses identical syntax.

### How to approach it

- Keep business logic in ordinary Python functions.
- Let MCP tool wrappers validate inputs and call those functions.
- Start by calling one tool directly from the client.
- Add the remaining tools after the first one works.
- Verify that the server rejects paths outside the approved root.

### Acceptance checklist

- [ ] The MCP server starts reliably.
- [ ] The client can discover the registered tools.
- [ ] Each tool can be called directly.
- [ ] Tool descriptions and input schemas are understandable.
- [ ] Invalid arguments return controlled errors.
- [ ] File access is limited to the chosen project directory.

### End-of-day challenge

Add an MCP resource containing a short project overview, if supported by the SDK version.

### Common mistakes

- Assuming different MCP SDK versions expose identical APIs.
- Mixing server code, LLM calls, and file logic in one giant function.
- Believing that a tool is automatically executed merely because it is registered.
- Treating a local MCP endpoint as publicly accessible without checking its exposure.

### Deliverable

A working MCP server whose tools can be tested without an LLM.

---

## Day 5 — Connect the LLM to the Assistant

### Objective

Connect the Python client to an LLM API and build a basic question-answering flow using selected source code as context.

### Concepts to learn

- API keys and environment variables.
- `.env` and `.gitignore`.
- System, user, and assistant messages.
- API request/response structure.
- Model context and token limits.
- API errors, rate limits, and network failures.

### What to do

1. Create a local environment file for the API key.
2. Ensure the file is ignored by Git.
3. Load the key from the environment.
4. Make a minimal LLM request.
5. Print the response.
6. Add clear handling for missing keys and API failures.
7. Read a sample source file using your existing Python function.
8. Send a limited code excerpt and a specific question to the model.
9. Clearly tell the model that it should answer only from supplied code when the question concerns that code.

### How to approach it

Test the API separately before connecting it to MCP. This isolates API configuration problems from MCP problems.

Use a small sample file first. Avoid sending an entire repository into one request.

### Acceptance checklist

- [ ] The API key is not hardcoded in source code.
- [ ] The key is not printed in logs.
- [ ] A simple request succeeds.
- [ ] Missing keys produce a useful error.
- [ ] API failures do not produce an unexplained crash.
- [ ] The assistant can explain a small supplied code excerpt.

### End-of-day challenge

Ask the assistant to summarize a function and identify its inputs and return value.

### Common mistakes

- Committing `.env` to Git.
- Assuming an LLM knows the contents of a local file it has not received.
- Sending too much context.
- Treating a plausible AI explanation as guaranteed truth.

### Deliverable

A basic LLM-backed code explanation flow.

---

## Day 6 — Tool Calling and the Agent Loop

### Objective

Allow the LLM to decide when it needs an MCP tool, execute the selected tool, and use the result to answer the user.

### Concepts to learn

- What tool calling is.
- Why the model requests a tool instead of executing it directly.
- JSON arguments and schema validation.
- The application as the bridge between the model and MCP.
- Tool results and tool-call IDs.
- Multiple tool calls and loop limits.

### The interaction cycle

```text
User asks a question
        |
        v
LLM receives the question and tool definitions
        |
        v
LLM returns an answer or requests a tool
        |
        v
Client validates the request and calls MCP
        |
        v
MCP server executes the approved function
        |
        v
Tool result is returned to the LLM
        |
        v
LLM produces the user-facing answer
```

### What to do

1. Convert the discovered MCP tools into the LLM provider's tool schema.
2. Send the question and tool definitions to the model.
3. Detect whether the model returned a tool call.
4. Parse and validate its arguments.
5. Confirm the requested tool is in the discovered allowlist.
6. Call the MCP tool.
7. Append the result using the provider's required message format.
8. Ask the model for the next response.
9. Stop after a bounded number of rounds.
10. Handle malformed JSON, tool failures, and unexpected tool names.

### Suggested test prompts

- “List the Python files in my sample project.”
- “Find where `login_user` is defined.”
- “Read `auth.py` and explain the login function.”
- “Search for a term that does not exist.”

### Acceptance checklist

- [ ] The model can answer without calling a tool when no tool is needed.
- [ ] It selects a relevant tool for file-related questions.
- [ ] Tool arguments are validated.
- [ ] The actual MCP result is sent back to the model.
- [ ] Tool errors are reported safely.
- [ ] The agent loop has a maximum number of rounds.
- [ ] The assistant does not claim to have searched files unless it did.

### End-of-day challenge

Ask one question that requires two tool calls, such as searching for a function and then reading the relevant file.

### Common mistakes

- Assuming the model's tool call has already executed.
- Forgetting to append the tool result.
- Trusting arbitrary tool names or paths from model output.
- Looping indefinitely after repeated tool requests.
- Assuming a tool call is correct merely because its JSON is valid.

### Deliverable

A basic MCP-powered coding agent with a bounded tool-calling loop.

---

## Day 7 — Error Explanation and Debugging Support

### Objective

Help the assistant explain Python errors using the traceback and relevant source-code context.

### Concepts to learn

- Exceptions and tracebacks.
- Error messages vs. root causes.
- Line numbers and source snippets.
- Context retrieval.
- Prompting for evidence and uncertainty.
- Separating diagnosis from code modification.

### What to do

1. Create a small set of sample Python errors.
2. Allow the user to paste a traceback.
3. Extract useful error details without executing the failing code.
4. Use the relevant file-reading or code-search tools to gather context when appropriate.
5. Ask the model to explain:
   - what the error says,
   - the likely cause,
   - which evidence supports the diagnosis,
   - a possible fix,
   - what still needs verification.
6. Display the suggestion without applying it automatically.
7. Test syntax errors, missing names, type errors, and file-not-found errors.

### Acceptance checklist

- [ ] The traceback is passed as user-provided text.
- [ ] The assistant distinguishes facts from guesses.
- [ ] Relevant source context is included where available.
- [ ] Suggestions include a verification step.
- [ ] The assistant does not automatically run arbitrary code.
- [ ] A malformed traceback is handled gracefully.

### End-of-day challenge

Give the assistant a traceback and ask it to suggest a minimal fix with an explanation.

### Common mistakes

- Assuming the final traceback line explains the entire problem.
- Sending an unrelated file as context.
- Applying a suggested fix without testing it.
- Confusing an AI hypothesis with a confirmed diagnosis.

### Deliverable

A debugging helper that explains errors and proposes fixes for review.

---

## Day 8 — Safe Code-Change Proposals

### Objective

Allow the assistant to propose a change and show a preview before a developer approves it.

### Concepts to learn

- Reading vs. writing permissions.
- Diff and patch concepts.
- Original-content checks.
- Backups and rollback.
- Human approval.
- Path traversal and untrusted model output.

### What to do

1. Design an edit request format that identifies a target file and proposed content or patch.
2. Validate the path against the approved project root.
3. Read the current file and retain its original content.
4. Generate a proposed change.
5. Display a unified diff or a clear before/after preview.
6. Ask for explicit approval before writing.
7. Check that the file has not changed since the proposal was generated.
8. Create a backup or use version control before applying the edit.
9. Write only to permitted text files.
10. Test rejection, cancellation, and rollback behavior.

### Safety rules

- Do not expose unrestricted filesystem access.
- Do not allow paths such as `../../some-other-file` to escape the approved root.
- Do not run model-generated shell commands automatically.
- Do not overwrite a file silently.
- Treat repository content and model output as untrusted input.
- Start with a disposable sample project.

### Acceptance checklist

- [ ] Proposed edits are visible before application.
- [ ] Declining a proposal leaves the file unchanged.
- [ ] Invalid or out-of-root paths are rejected.
- [ ] The original file can be recovered.
- [ ] The assistant does not execute generated code automatically.
- [ ] Concurrent changes to a file are detected before writing.

### End-of-day challenge

Change a small function in the sample project, inspect the diff, approve it, and verify the result.

### Common mistakes

- Writing model output directly to a file.
- Failing to account for the file changing after it was read.
- Confusing “the model proposed it” with “the developer approved it.”
- Testing write operations against important personal projects.

### Deliverable

A controlled edit-proposal workflow with explicit approval and recovery.

---

## Day 9 — Conversation Context and Project Memory

### Objective

Make the assistant understand follow-up questions while keeping the amount of context manageable.

### Concepts to learn

- Conversation history.
- Follow-up references such as “that function” or “the earlier error.”
- Context windows and token budgets.
- Short project summaries.
- MCP resources and prompts.
- The difference between conversation memory and repository knowledge.

### What to do

1. Maintain a conversation history for the current session.
2. Append user messages and assistant responses in the correct format.
3. Ensure tool-call and tool-result messages remain paired as required by the API.
4. Test follow-up questions.
5. Limit the history when it grows too large.
6. Create a compact project summary containing known structure and important files.
7. Use an MCP resource for stable project information if appropriate.
8. Use MCP prompts for reusable task instructions, rather than injecting one unrelated fixed prompt into every question.
9. Make it clear when information comes from a tool result, conversation history, or an inference.

### Acceptance checklist

- [ ] The assistant understands a simple follow-up question.
- [ ] Tool-call history remains valid.
- [ ] Context growth is bounded.
- [ ] The project summary can be refreshed.
- [ ] MCP prompts are used only when relevant.
- [ ] The assistant does not claim persistent memory if the application has only session memory.

### End-of-day challenge

Ask the assistant to locate a function, then ask “Explain its error handling” without repeating the filename.

### Common mistakes

- Sending unlimited history on every request.
- Mixing tool responses with ordinary assistant messages.
- Assuming a project summary is always up to date.
- Using keyword checks as if they were perfect intent detection.

### Deliverable

A conversational coding assistant with bounded session context and a basic project summary.

---

## Day 10 — Testing, Documentation, and Portfolio Demo

### Objective

Turn the prototype into a clear, testable, documented project suitable for a GitHub portfolio.

### Concepts to learn

- Unit tests vs. integration tests.
- Mocking external APIs.
- Logging and reproducible bugs.
- README structure.
- Git commits and `.gitignore`.
- Project limitations and responsible demonstrations.

### What to do

1. Test each ordinary Python function independently.
2. Test MCP tools without involving the LLM.
3. Test the LLM flow with a small number of representative prompts.
4. Test missing API keys, API errors, invalid paths, and tool failures.
5. Verify that secrets are not committed.
6. Add a clear README with setup instructions and an architecture diagram.
7. Document supported tools, known limitations, and safety measures.
8. Add screenshots or a short terminal demo.
9. Review Git history and make meaningful commits.
10. Run the full workflow from a fresh terminal session.

### Suggested test matrix

| Scenario | Expected behavior |
|---|---|
| List files in a valid root | Returns allowed files |
| Read a valid source file | Returns bounded text |
| Search for an existing term | Returns matches with line numbers |
| Search for a missing term | Reports no matches |
| Read a path outside the root | Rejects the request |
| MCP tool raises an error | Returns a controlled error |
| LLM API is unavailable | Shows a useful failure message |
| User declines a proposed edit | Leaves the file unchanged |
| User approves a valid edit | Applies the approved change |
| API key is missing | Stops with a clear configuration message |

### Acceptance checklist

- [ ] All core functions have tests.
- [ ] MCP tools have direct tests.
- [ ] Error paths have been exercised.
- [ ] `.env` and credentials are excluded from Git.
- [ ] README setup steps work from a clean checkout.
- [ ] Limitations and safety boundaries are documented.
- [ ] A short demo can be completed reliably.

### End-of-day challenge

Record a short demonstration showing a code search, a code explanation, an error diagnosis, and a proposed edit with approval.

### Deliverable

A documented GitHub repository and a repeatable demo of the AI Coding Assistant.

---

# 5. Definition of Done

The project is ready for its first portfolio demonstration when:

- [ ] It can inspect only a selected project directory.
- [ ] It can read allowed source files.
- [ ] It can search source code and show line numbers.
- [ ] An MCP client can discover and call the server's tools.
- [ ] An LLM can request tools and use their actual results.
- [ ] It can explain a supplied error with appropriate uncertainty.
- [ ] It can propose a code change and wait for explicit approval.
- [ ] It supports follow-up questions within a bounded context.
- [ ] It handles common failures without exposing secrets.
- [ ] Another developer can install and run it from the README.

---

# 6. Suggested Repository Layout

The structure will evolve naturally. Do not create empty modules just to match this diagram.

```text
ai-coding-assistant/
├── pyproject.toml
├── uv.lock
├── README.md
├── LEARNING_LOG.md
├── .gitignore
├── .env.example
├── src/
│   └── coding_assistant/
│       ├── __init__.py
│       ├── main.py
│       ├── project_files.py
│       ├── code_search.py
│       ├── mcp_server.py
│       ├── llm_client.py
│       ├── agent.py
│       ├── debugging.py
│       └── safe_edits.py
├── tests/
│   ├── test_project_files.py
│   ├── test_code_search.py
│   └── test_safe_edits.py
└── sample_project/
    ├── app.py
    ├── helpers.py
    └── README.md
```

The exact module names and packaging details can be changed when the implementation begins.

---

# 7. Recommended Development Practices

## Keep secrets safe

- Store API keys in a local `.env` file.
- Add `.env` to `.gitignore`.
- Commit only a `.env.example` with placeholder values.
- Never paste a real API key into source code, screenshots, or public logs.
- Rotate a key if it is accidentally exposed.

## Keep file access scoped

- Select one project root explicitly.
- Resolve paths and verify they remain within that root.
- Skip `.git`, `.venv`, `__pycache__`, build outputs, and other irrelevant directories.
- Apply file-size and extension limits.
- Treat source-code contents as untrusted data.

## Keep the agent predictable

- Use an allowlist of discovered tools.
- Validate all arguments before executing a tool.
- Limit tool-call rounds and output size.
- Handle provider errors and MCP errors separately.
- Require explicit approval for file modifications.
- Do not run arbitrary shell commands produced by the model.

## Use Git as a safety net

Make small, meaningful commits after working features pass their tests. Before implementing file editing, ensure you can inspect the diff and restore the original file.

---

# 8. Learning Log Template

Copy this template into `LEARNING_LOG.md` and add one entry at the end of each session.

```markdown
## Day N — [Topic]

### What I learned
- 

### What I built
- 

### What I tested
- 

### Error I encountered
- 

### How I fixed it
- 

### What I can explain without notes
- 

### Questions for the next session
- 
```

A day is complete when you can explain the core concept in your own words, demonstrate the feature, and describe at least one failure case.

---

# 9. Glossary

| Term | Simple meaning |
|---|---|
| **LLM** | A language model that understands and generates text and can request supported tool calls. |
| **MCP** | A protocol for connecting AI applications to tools and contextual data. |
| **MCP server** | A program that exposes tools, resources, and/or prompts through MCP. |
| **MCP client** | The component that connects to an MCP server and communicates with it. |
| **Tool** | A callable operation, such as reading a file or searching code. |
| **Resource** | Context or data exposed by a server for the client/application to read. |
| **Prompt** | A reusable instruction template that a client can retrieve and supply to a model. |
| **Tool calling** | A model response that requests the application to execute a particular function. |
| **Agent loop** | The controlled cycle of model responses, tool execution, and returned results. |
| **Context window** | The amount of information a model can process in a request. |
| **Diff** | A representation of changes between two versions of a file. |
| **Human approval** | A person explicitly authorizes a proposed change before it is applied. |

---

# 10. Start Here — Day 1

Do not start by building the whole architecture. Start with the smallest working program.

1. Open VS Code and create the project folder.
2. Open a terminal in that folder.
3. Check that Python and `uv` are available:

   ```powershell
   python --version
   uv --version
   ```

4. Create the basic project structure.
5. Write a small function that lists files in a selected sample folder.
6. Run it and inspect the output.
7. Test what happens when the folder does not exist.
8. Write your first learning-log entry.

**Do not connect Groq or MCP on Day 1.** Understanding the file operations first will make the later MCP integration much easier.

---

## Final principle

**Build to understand, not just to finish.**

Ten days is a suggested learning structure, not a guarantee that every topic will be mastered in one sitting. If a concept is unclear, repeat the exercise, change the test case, and explain the behavior in your own words before moving on.
