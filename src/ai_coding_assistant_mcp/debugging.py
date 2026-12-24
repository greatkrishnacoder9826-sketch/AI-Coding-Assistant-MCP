"""Pure Python traceback parsing, code-window extraction, and debug prompt helpers."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

# Matches standard frames:   File "path.py", line 42, in func_name
# and SyntaxError frames:  File "path.py", line 42
_FRAME_PATTERN = re.compile(
    r'^\s*File\s+"(?P<file>[^"]+)",\s+line\s+(?P<line>\d+)(?:,\s+in\s+(?P<function>.+))?\s*$'
)

# Matches final exception lines such as:
#   NameError: name 'z' is not defined
#   FileNotFoundError: [Errno 2] No such file or directory: 'x.txt'
#   ValueError
_ERROR_LINE_PATTERN = re.compile(
    r"^(?P<type>[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Interrupt|Exit|Warning))(?::\s*(?P<message>.*))?$"
)

_IGNORED_FRAME_PREFIXES = ("<",)
_IGNORED_PATH_MARKERS = (
    "/site-packages/",
    "/dist-packages/",
    "/lib/python",
    "/.venv/",
    "/venv/",
)


def parse_traceback(traceback_text: str) -> dict[str, Any]:
    """Parse a Python traceback into structured fields without failing on malformed input.

    Returns a dictionary with keys:
    - ``is_valid`` (bool): True if at least one traceback frame or exception header was parsed.
    - ``error_type`` (str | None): Exception class name (e.g. ``NameError``).
    - ``error_message`` (str | None): Exception message text, if present.
    - ``frames`` (list[dict]): Each frame has ``file``, ``line_number``, and ``function``.
    - ``raw_text`` (str): Original input text.
    """
    if not isinstance(traceback_text, str) or not traceback_text.strip():
        return {
            "is_valid": False,
            "error_type": None,
            "error_message": None,
            "frames": [],
            "raw_text": traceback_text if isinstance(traceback_text, str) else "",
        }

    lines = traceback_text.splitlines()
    frames: list[dict[str, Any]] = []
    has_traceback_header = any("Traceback (most recent call last):" in line for line in lines)

    for line in lines:
        frame_match = _FRAME_PATTERN.match(line)
        if frame_match:
            frames.append(
                {
                    "file": frame_match.group("file").strip(),
                    "line_number": int(frame_match.group("line")),
                    "function": (frame_match.group("function") or "<syntax>").strip(),
                }
            )

    error_type: str | None = None
    error_message: str | None = None
    for line in reversed(lines):
        stripped = line.strip()
        if not stripped:
            continue
        # Ignore pointer/caret lines from Python 3.11+ tracebacks (e.g. "~~~~^~~~")
        if set(stripped) <= {"^", "~", " "}:
            continue
        err_match = _ERROR_LINE_PATTERN.match(stripped)
        if err_match:
            error_type = err_match.group("type")
            raw_msg = err_match.group("message")
            error_message = raw_msg.strip() if raw_msg and raw_msg.strip() else None
            break

    is_valid = bool(frames or (has_traceback_header and error_type) or error_type)
    return {
        "is_valid": is_valid,
        "error_type": error_type,
        "error_message": error_message,
        "frames": frames,
        "raw_text": traceback_text,
    }


def extract_code_window(content: str, line_number: int, radius: int = 5) -> str:
    """Return lines around ``line_number`` with line numbers and a ``>>>`` marker."""
    if isinstance(line_number, bool) or line_number < 1:
        raise ValueError("line_number must be a positive integer.")
    if isinstance(radius, bool) or radius < 0:
        raise ValueError("radius must be a non-negative integer.")

    lines = content.splitlines()
    if not lines:
        return "(File is empty.)"

    total_lines = len(lines)
    start_line = max(1, line_number - radius)
    end_line = min(total_lines, line_number + radius)
    if start_line > end_line:
        return (
            f"(Requested line {line_number} is beyond end of file; "
            f"file has {total_lines} line(s).)"
        )

    width = len(str(end_line))
    formatted: list[str] = []
    for idx in range(start_line, end_line + 1):
        marker = ">>> " if idx == line_number else "    "
        formatted.append(f"{marker}{idx:>{width}} | {lines[idx - 1]}")
    return "\n".join(formatted)


def match_frame_to_repo_path(frame_file: str, repo_paths: Sequence[str]) -> str | None:
    """Map a traceback frame file path to a path inside the repository, or None if external."""
    normalized = frame_file.strip().replace("\\", "/")
    if not normalized or normalized.startswith(_IGNORED_FRAME_PREFIXES):
        return None

    lowered = normalized.lower()
    if any(marker in lowered for marker in _IGNORED_PATH_MARKERS):
        return None

    cleaned = normalized.lstrip("./")
    repo_set = set(repo_paths)
    if cleaned in repo_set:
        return cleaned

    # Match the longest suffix when the traceback contains a local absolute path
    # such as C:/Users/dev/project/src/app.py -> src/app.py.
    suffix_matches = [
        repo_path
        for repo_path in repo_paths
        if cleaned.endswith("/" + repo_path) or cleaned == repo_path
    ]
    if suffix_matches:
        return max(suffix_matches, key=len)

    basename = cleaned.rsplit("/", 1)[-1]
    basename_matches = [
        repo_path
        for repo_path in repo_paths
        if repo_path.rsplit("/", 1)[-1] == basename
    ]
    if len(basename_matches) == 1:
        return basename_matches[0]

    return None


def build_debug_prompt(traceback_text: str, owner: str, repo: str) -> str:
    """Build a structured debugging prompt requiring tool-backed evidence and 5 sections."""
    return (
        f"Diagnose the following Python error in repository {owner}/{repo}.\n"
        "Use `inspect_error` (and `read_repo_file` / `search_repo_code` if needed) to inspect "
        "the relevant source code before answering. Do NOT guess uninspected code and do NOT "
        "claim to have applied any edit.\n\n"
        "Traceback:\n"
        f"```text\n{traceback_text.strip()}\n```\n\n"
        "Structure your response with these exact 5 sections:\n"
        "1. What the error says\n"
        "2. Likely cause\n"
        "3. Evidence from source code\n"
        "4. Minimal suggested fix\n"
        "5. What still needs verification"
    )
