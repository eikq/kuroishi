"""Read-only, incremental-cached Claude Code session, subagent, image, and chat monitor."""

from __future__ import annotations

import base64
import collections
import difflib
import hashlib
import json
import os
import re
import struct
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_SKIP_TYPES = frozenset(
    {
        "api-request-blob",
        "api-request-shape",
        "api-request-route",
        "file-history-snapshot",
        "file-history-delta",
        "attachment",
        "mode",
        "permission-mode",
        "atis-latch",
        "queue-operation",
        "last-prompt",
        "tools-used",
        "cost-state",
    }
)

_LOCAL_CMD_RE = re.compile(
    r"^\s*<(?:local-command-[a-z-]+|command-name|command-message|command-args)\b",
    re.IGNORECASE,
)
_PASTED_OPEN_RE = re.compile(r"<pasted_content\b[^>]*>", re.IGNORECASE)
_PASTED_CLOSE_RE = re.compile(r"</pasted_content>", re.IGNORECASE)
_WF_NAME_RE = re.compile(r"""name\s*:\s*['"]([^'"]+)['"]""")
_WF_DESC_RE = re.compile(r"""description\s*:\s*['"]([^'"]+)['"]""")
_IMAGE_ID_RE = re.compile(r"^[0-9a-f]{16}$")

# Strictly raster image types (SVG intentionally excluded to prevent script execution)
_SAFE_IMAGE_EXTS: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}
_EXT_FOR_MEDIA: Dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/bmp": "bmp",
}
_SAFE_MEDIA_TYPES = frozenset(_SAFE_IMAGE_EXTS.values())

_MAX_LRU_ITEMS = 64
_MAX_LRU_BYTES = 64 * 1024 * 1024  # 64 MiB total RAM cap
_MAX_FILE_MAP_ITEMS = 512
_MAX_LOCAL_FILE_BYTES = 20 * 1024 * 1024  # 20 MiB single-file cap
_MAX_DIFF_PREVIEW_CHARS = 4000
_MAX_PLAN_CHARS = 32768
_PLAN_BASENAMES = frozenset({"PLAN.MD", "ARCHITECTURE.MD", "DESIGN.MD", "SPEC.MD"})

_SUBAGENT_TONES = ("sage", "slate", "amber", "indigo", "plum", "teal")

_STATE_PRIORITY = {
    "generating": 0,
    "thinking": 1,
    "prefill": 2,
    "tool_use": 3,
    "queued": 4,
    "idle": 5,
    "done": 6,
}


def _parse_iso_ts(raw: Any) -> Optional[float]:
    """Parse an ISO-8601 timestamp string into a UTC epoch float."""
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _clean_user_text(raw: str) -> str:
    cleaned = _PASTED_OPEN_RE.sub("", raw)
    cleaned = _PASTED_CLOSE_RE.sub("", cleaned)
    return cleaned.strip()


def _extract_block_text(content: Any, include_image_placeholder: bool = True) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                btype = item.get("type")
                if btype == "text" and isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif btype == "image" and include_image_placeholder:
                    parts.append("[Image attached]")
        return "\n".join(p for p in parts if p)
    return ""


def _short_path(path_str: str) -> str:
    if not path_str:
        return ""
    norm = path_str.replace("\\", "/").rstrip("/")
    parts = [p for p in norm.split("/") if p]
    if len(parts) <= 2:
        return norm
    return "/".join(parts[-2:])


def _basename(path_str: str) -> str:
    if not path_str:
        return ""
    norm = path_str.replace("\\", "/").rstrip("/")
    parts = [p for p in norm.split("/") if p]
    return parts[-1] if parts else norm


def _is_safe_image_path(path_str: str) -> bool:
    if not path_str:
        return False
    return Path(path_str).suffix.lower() in _SAFE_IMAGE_EXTS


def _sniff_image_dimensions(raw: bytes, media_type: str) -> Tuple[Optional[int], Optional[int]]:
    """Extract (width, height) from PNG/GIF/BMP headers using pure stdlib."""
    try:
        if media_type == "image/png" and len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", raw[16:24])
            return int(w), int(h)
        if media_type == "image/gif" and len(raw) >= 10 and raw[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", raw[6:10])
            return int(w), int(h)
        if media_type == "image/bmp" and len(raw) >= 26 and raw[:2] == b"BM":
            w, h = struct.unpack("<ii", raw[18:26])
            return abs(int(w)), abs(int(h))
    except Exception:
        pass
    return None, None


def _diff_line_counts(old_text: str, new_text: str) -> Tuple[int, int]:
    """Compute (added_lines, removed_lines) via SequenceMatcher without double-counting context."""
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "replace":
            removed += i2 - i1
            added += j2 - j1
    return added, removed


def _make_unified_diff(old_text: str, new_text: str, label: str, is_create: bool = False) -> str:
    """Build a compact bounded unified diff preview (<= 4000 chars)."""
    try:
        if is_create:
            new_lines = new_text.splitlines()[:120]
            diff_lines = list(
                difflib.unified_diff(
                    [],
                    new_lines,
                    fromfile="/dev/null",
                    tofile=f"b/{label}",
                    lineterm="",
                    n=0,
                )
            )
            if len(new_text.splitlines()) > 120:
                diff_lines.append("... (truncated)")
        else:
            diff_lines = list(
                difflib.unified_diff(
                    old_text.splitlines(),
                    new_text.splitlines(),
                    fromfile=f"a/{label}",
                    tofile=f"b/{label}",
                    lineterm="",
                    n=2,
                )
            )
        return _truncate("\n".join(diff_lines), _MAX_DIFF_PREVIEW_CHARS)
    except Exception:
        return ""


def _truncate_words(text: str, limit: int = 68) -> str:
    if len(text) <= limit:
        return text
    cut = text[: max(1, limit - 1)].rstrip()
    sp = cut.rfind(" ")
    if sp >= limit // 2:
        cut = cut[:sp].rstrip(" ,;:-")
    return cut + "…"


_XML_BLOCK_RE = re.compile(
    r"<(?:system-reminder|task-notification|scheduled-task|local-command-[a-z-]+|command-(?:name|message|args))\b[^>]*>.*?</(?:system-reminder|task-notification|scheduled-task|local-command-[a-z-]+|command-(?:name|message|args))>",
    re.IGNORECASE | re.DOTALL,
)
_XML_OPEN_UNCLOSED_RE = re.compile(
    r"<(?:system-reminder|task-notification|scheduled-task|local-command-[a-z-]+|command-(?:name|message|args))\b[^>]*>?",
    re.IGNORECASE,
)
_XML_ANY_TAG_RE = re.compile(r"</?[a-z][a-z0-9_-]*(?:\s+[^>]*)?>", re.IGNORECASE)
_SCHED_NAME_RE = re.compile(
    r"""<scheduled-task\b[^>]*\bname\s*=\s*["']([^"'<>\r\n]+)""",
    re.IGNORECASE,
)
_AT_DQUOTED_PATH_RE = re.compile(r"""@"([^"\r\n]+)"?""")
_AT_SQUOTED_PATH_RE = re.compile(r"""@'([^'\r\n]+)'?""")
_AT_BARE_PATH_RE = re.compile(r"""@(?:[A-Za-z]:[\\/]|/)[^\s]+""")
_EMOJI_RE = re.compile(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0e\ufe0f\u200d]+")


def _clean_session_title(raw: str, fallback: str = "") -> str:
    """Sanitize raw transcript text or aiTitle into a clean, human-readable session title."""
    if not raw or not isinstance(raw, str):
        return fallback
    s = raw.strip()
    if not s:
        return fallback

    m_sched = _SCHED_NAME_RE.search(s)
    if m_sched:
        sched_name = _EMOJI_RE.sub("", m_sched.group(1)).strip().rstrip("….")
        if sched_name:
            return _truncate_words(f"Scheduled: {sched_name}", 68)

    # Remove paired system/scheduled XML blocks and unclosed/truncated system tags
    s = _XML_BLOCK_RE.sub(" ", s)
    s = _XML_OPEN_UNCLOSED_RE.sub(" ", s)
    s = _XML_ANY_TAG_RE.sub(" ", s)

    # Pick first non-empty line after stripping wrapper tags
    lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    if not lines:
        return fallback
    line = lines[0]

    # Strip @"C:\..." / @'...' / @C:\... file attachments while remembering filename as fallback
    attached_names: List[str] = []

    def _capture_path(match: re.Match[str]) -> str:
        raw_p = match.group(1) if match.lastindex else match.group(0).lstrip("@")
        bn = _basename(raw_p.strip().rstrip("…."))
        if bn:
            attached_names.append(bn)
        return " "

    line = _AT_DQUOTED_PATH_RE.sub(_capture_path, line)
    line = _AT_SQUOTED_PATH_RE.sub(_capture_path, line)
    line = _AT_BARE_PATH_RE.sub(_capture_path, line)

    # Strip non-BMP emojis, dingbats, and leading Markdown syntax (#, *, >, -, `)
    line = _EMOJI_RE.sub("", line)
    line = re.sub(r"^[\s#>*`\-•·]+", "", line)
    line = re.sub(r"\s+", " ", line).strip()

    if not line and attached_names:
        line = _EMOJI_RE.sub("", attached_names[0]).strip()
    if not line:
        return fallback
    return _truncate_words(line, 68)


_SHELL_ACTION_VERB_RE = re.compile(
    r"^(?:read|find|list|check|inspect|verify|search|create|edit|update|fix|build|test|run|"
    r"install|delete|remove|add|show|get|print|count|compare|parse|write|clean|start|stop|"
    r"restart|download|extract|locate|append|scan|view|open|copy|move|diff|lint|format|"
    r"compile|bundle|deploy|fetch|query|audit|measure|dump)\b",
    re.IGNORECASE,
)
_SIMPLE_BARE_CMD_RE = re.compile(r"^[A-Za-z0-9._-]+(?:\s+[A-Za-z0-9._:/-]+){0,3}$")
_TPS_SUFFIX_RE = re.compile(r"\s*\(\s*\d+(?:\.\d+)?\s*(?:t/s|tok/s)\s*\)\s*$", re.IGNORECASE)


def _build_step_summary(tools: List[Dict[str, Any]]) -> str:
    """Produce a concise 1-line tool summary (specific for 1 tool, grouped for N)."""
    if not tools:
        return ""

    if len(tools) == 1:
        t = tools[0]
        lname = str(t.get("name") or "").lower()
        cat = str(t.get("category") or "")
        base = _basename(str(t.get("filename") or t.get("target") or ""))
        target = str(t.get("target") or "").strip()
        summary = str(t.get("summary") or "").strip()

        if lname == "enterplanmode":
            return "Entered plan mode"
        if lname == "exitplanmode":
            return "Proposed a plan"
        if lname in ("todowrite", "taskcreate", "taskupdate"):
            return "Updated todos"
        if lname == "read":
            if cat == "image" or t.get("images"):
                return f"Viewed image {base}" if base else "Viewed an image"
            return f"Read {base}" if base else "Read a file"
        if lname == "write":
            return f"Created {base}" if base else "Created a file"
        if lname in ("edit", "multiedit", "notebookedit") or "multi_edit" in lname:
            return f"Edited {base}" if base else "Edited a file"
        if lname in ("bash", "powershell", "shell", "run_command"):
            if summary and summary != target:
                desc_clean = _truncate_words(summary, 52)
                if _SHELL_ACTION_VERB_RE.match(desc_clean):
                    return desc_clean[0].upper() + desc_clean[1:]
                if len(desc_clean) <= 44:
                    return f"Ran {desc_clean}"
            if target and len(target) <= 32 and _SIMPLE_BARE_CMD_RE.match(target):
                return f"Ran {target}"
            if lname == "powershell":
                return "Ran PowerShell"
            if lname == "bash":
                return "Ran Bash"
            return "Ran a command"
        if lname == "grep":
            return f"Searched '{_truncate(target, 28)}'" if target else "Searched codebase"
        if lname == "glob":
            return f"Found files {_truncate(target, 28)}" if target else "Searched codebase"
        if lname in ("agent", "task"):
            return f"Ran agent {_truncate(target, 32)}" if target else "Ran an agent"
        if lname == "workflow":
            return f"Ran workflow {_truncate(target, 32)}" if target else "Ran a workflow"
        if "screenshot" in lname or "screen_capture" in lname:
            return "Captured screen"
        if lname == "subagenthandback":
            return "Reported back"
        return _truncate(str(t.get("headline") or summary or "Used a tool"), 52)

    order: List[str] = []
    counts: Dict[str, int] = {}
    first_img_name = ""

    def _bump(key: str) -> None:
        if key not in counts:
            order.append(key)
            counts[key] = 0
        counts[key] += 1

    for t in tools:
        lname = str(t.get("name") or "").lower()
        cat = str(t.get("category") or "")
        if lname == "enterplanmode":
            _bump("enter_plan")
        elif lname == "exitplanmode":
            _bump("exit_plan")
        elif lname in ("todowrite", "taskcreate", "taskupdate"):
            _bump("todos")
        elif lname == "read":
            if cat == "image" or t.get("images"):
                if not first_img_name:
                    first_img_name = _basename(str(t.get("filename") or t.get("target") or ""))
                _bump("view_image")
            else:
                _bump("read_file")
        elif lname == "write":
            _bump("create_file")
        elif lname in ("edit", "multiedit", "notebookedit") or "multi_edit" in lname:
            _bump("edit_file")
        elif lname in ("bash", "powershell", "shell", "run_command"):
            _bump("run_cmd")
        elif lname in ("grep", "glob"):
            _bump("search")
        elif lname in ("agent", "task"):
            _bump("agent")
        elif lname == "workflow":
            _bump("workflow")
        elif "screenshot" in lname or "screen_capture" in lname:
            _bump("screenshot")
        elif lname == "subagenthandback":
            _bump("handback")
        else:
            _bump("other")

    clauses: List[str] = []
    for key in order[:3]:
        n = counts[key]
        if key == "enter_plan":
            clauses.append("entered plan mode")
        elif key == "exit_plan":
            clauses.append("proposed a plan")
        elif key == "todos":
            clauses.append("updated todos")
        elif key == "view_image":
            if n == 1:
                clauses.append(f"viewed image {first_img_name}" if first_img_name else "viewed an image")
            else:
                clauses.append(f"viewed {n} images")
        elif key == "read_file":
            clauses.append("read a file" if n == 1 else f"read {n} files")
        elif key == "create_file":
            clauses.append("created a file" if n == 1 else f"created {n} files")
        elif key == "edit_file":
            clauses.append("edited a file" if n == 1 else f"edited {n} files")
        elif key == "run_cmd":
            clauses.append("ran a command" if n == 1 else f"ran {n} commands")
        elif key == "search":
            clauses.append("searched codebase" if n == 1 else f"searched {n} times")
        elif key == "agent":
            clauses.append("ran an agent" if n == 1 else f"ran {n} agents")
        elif key == "workflow":
            clauses.append("ran a workflow" if n == 1 else f"ran {n} workflows")
        elif key == "screenshot":
            clauses.append("captured screen" if n == 1 else f"captured {n} screens")
        elif key == "handback":
            clauses.append("reported back")
        else:
            clauses.append("used a tool" if n == 1 else f"used {n} tools")

    if not clauses:
        return ""
    joined = ", ".join(clauses)
    return joined[0].upper() + joined[1:]


def _norm_path_key(path_str: str) -> str:
    norm = path_str.replace("\\", "/").strip()
    return norm.lower() if os.name == "nt" else norm


def _is_claude_plan_path(path_str: str) -> bool:
    norm = path_str.replace("\\", "/").lower()
    return "/.claude/plans/" in norm and norm.endswith(".md")


def _extract_markdown_title(md: str, fallback: str) -> str:
    for line in md.splitlines()[:30]:
        s = line.strip()
        if s.startswith("#"):
            heading = s.lstrip("#").strip()
            if heading:
                return _truncate(heading, 100)
    return fallback


def _parse_workflow_script(script: str) -> Tuple[str, str]:
    name = ""
    desc = ""
    if script:
        m_name = _WF_NAME_RE.search(script)
        if m_name:
            name = m_name.group(1).strip()
        m_desc = _WF_DESC_RE.search(script)
        if m_desc:
            desc = m_desc.group(1).strip()
    return name, desc


def _short_agent_label(label: str, role: str) -> str:
    """Produce a concise, friendly sidebar display name for an agent."""
    if role == "main":
        return "Main"
    s = (label or "").strip()
    if not s:
        return "Agent"
    # Strip common workflow prefixes like "impl:shaders" -> "shaders"
    if ":" in s:
        prefix, rest = s.split(":", 1)
        if prefix.strip().lower() in ("impl", "implement", "build", "task", "agent") and rest.strip():
            s = rest.strip()
    # Strip verbose prose prefixes/suffixes like "Implement UI module" -> "UI"
    s = re.sub(r"^(?:implement|build|create|write|update|fix)\s+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+module$", "", s, flags=re.IGNORECASE)
    s = s.strip() or label.strip()
    return _truncate(s, 24)


def _deterministic_avatar_tone(agent_id: str, role: str) -> str:
    if role == "main":
        return "terracotta"
    digest = hashlib.sha256((agent_id or "agent").encode("utf-8")).hexdigest()
    return _SUBAGENT_TONES[int(digest[:8], 16) % len(_SUBAGENT_TONES)]


def _summarize_tool(name: str, inp: Any) -> Dict[str, Any]:
    """Produce rich metadata & previews for a Claude Code tool_use block."""
    d = inp if isinstance(inp, dict) else {}
    raw_name = (name or "Tool").strip()
    lname = raw_name.lower()

    verb = raw_name
    category = "other"
    filename = ""
    target = ""
    summary = raw_name
    headline = raw_name
    input_preview = ""
    added_lines: Optional[int] = None
    removed_lines: Optional[int] = None
    raw_file_path = ""

    if lname == "read":
        raw_file_path = str(d.get("file_path") or d.get("path") or "")
        short = _short_path(raw_file_path)
        base = _basename(raw_file_path)
        filename = short or base
        target = filename or raw_file_path
        if _is_safe_image_path(raw_file_path):
            verb = "Viewed image"
            category = "image"
            headline = f"Viewed image {base or filename}"
            summary = headline
        else:
            verb = "Read"
            category = "file"
            extra = ""
            if d.get("offset") is not None or d.get("limit") is not None:
                extra = f" (L{d.get('offset', 1)}+{d.get('limit', '')})"
            summary = f"Read {filename}{extra}" if filename else "Read file"
            headline = summary
        input_preview = raw_file_path

    elif lname == "edit":
        raw_file_path = str(d.get("file_path") or d.get("path") or "")
        filename = _short_path(raw_file_path)
        target = filename or raw_file_path
        verb = "Edited"
        category = "edit"
        old_s = str(d.get("old_string") or "")
        new_s = str(d.get("new_string") or "")
        added_lines, removed_lines = _diff_line_counts(old_s, new_s)
        summary = f"Edit {filename}" if filename else "Edit file"
        headline = f"Edited {filename}" if filename else "Edited file"
        if old_s or new_s:
            input_preview = f"--- old\n{old_s[:900]}\n+++ new\n{new_s[:900]}"
        else:
            input_preview = json.dumps(d, ensure_ascii=False)

    elif lname == "multiedit" or "multi_edit" in lname:
        raw_file_path = str(d.get("file_path") or d.get("path") or "")
        filename = _short_path(raw_file_path)
        target = filename or raw_file_path
        verb = "Edited"
        category = "edit"
        edits = d.get("edits") if isinstance(d.get("edits"), list) else []
        tot_add = 0
        tot_rem = 0
        for ed in edits:
            if isinstance(ed, dict):
                a, r = _diff_line_counts(str(ed.get("old_string") or ""), str(ed.get("new_string") or ""))
                tot_add += a
                tot_rem += r
        if edits:
            added_lines, removed_lines = tot_add, tot_rem
        summary = f"Edit {filename}" if filename else "Edit file"
        headline = f"Edited {filename}" if filename else "Edited file"
        input_preview = json.dumps(d, ensure_ascii=False)

    elif lname == "write":
        raw_file_path = str(d.get("file_path") or d.get("path") or "")
        filename = _short_path(raw_file_path)
        target = filename or raw_file_path
        verb = "Created"
        category = "edit"
        content = str(d.get("content") or "")
        lines = len(content.splitlines())
        added_lines = lines
        removed_lines = 0
        summary = f"Write {filename} ({lines} lines)" if filename else "Write file"
        headline = f"Created {filename}" if filename else "Created file"
        input_preview = content

    elif lname == "notebookedit":
        raw_file_path = str(d.get("notebook_path") or d.get("file_path") or "")
        filename = _short_path(raw_file_path)
        target = filename or raw_file_path
        verb = "Edited"
        category = "edit"
        new_src = str(d.get("new_source") or "")
        if new_src:
            added_lines = len(new_src.splitlines())
            removed_lines = 0
        summary = f"Edit {filename}" if filename else "Edit notebook"
        headline = f"Edited {filename}" if filename else "Edited notebook"
        input_preview = new_src or json.dumps(d, ensure_ascii=False)

    elif lname in ("bash", "powershell", "shell", "run_command"):
        cmd = str(d.get("command") or "").strip()
        desc = str(d.get("description") or "").strip()
        first_line = cmd.splitlines()[0] if cmd else ""
        verb = "Ran"
        category = "shell"
        target = _truncate(first_line, 80)
        summary = _truncate(desc or target or "Run shell command", 140)
        headline = _truncate(f"Ran {desc or first_line}" if (desc or first_line) else "Ran shell command", 120)
        input_preview = cmd

    elif lname == "grep":
        pat = str(d.get("pattern") or "")
        path = _short_path(str(d.get("path") or ""))
        verb = "Searched"
        category = "search"
        filename = path
        target = _truncate(pat, 60)
        summary = _truncate(f"Grep /{target}/" + (f" in {path}" if path else ""), 140)
        headline = _truncate(f"Searched '{target}'" + (f" in {path}" if path else ""), 120)
        input_preview = json.dumps(d, ensure_ascii=False)

    elif lname == "glob":
        pat = str(d.get("pattern") or "")
        path = _short_path(str(d.get("path") or ""))
        verb = "Found files"
        category = "search"
        filename = path
        target = _truncate(pat, 60)
        summary = _truncate(f"Glob {target}" + (f" in {path}" if path else ""), 140)
        headline = _truncate(f"Found files {target}" + (f" in {path}" if path else ""), 120)
        input_preview = json.dumps(d, ensure_ascii=False)

    elif lname == "workflow":
        script = str(d.get("script") or "")
        wf_name, wf_desc = _parse_workflow_script(script)
        verb = "Ran workflow"
        category = "agent"
        target = wf_name or "workflow"
        summary = _truncate(wf_desc or f"Workflow {target}", 160)
        headline = _truncate(f"Ran workflow {target}" + (f" — {wf_desc}" if wf_desc else ""), 140)
        input_preview = script or json.dumps(d, ensure_ascii=False)

    elif lname in ("agent", "task"):
        desc = str(d.get("description") or d.get("subagent_type") or "").strip()
        prompt = str(d.get("prompt") or "")
        verb = "Spawned agent"
        category = "agent"
        target = _truncate(desc, 80)
        summary = _truncate(f"Subagent: {target}" if target else "Spawn subagent", 140)
        headline = _truncate(f"Spawned agent: {target}" if target else "Spawned subagent", 120)
        input_preview = prompt or json.dumps(d, ensure_ascii=False)

    elif lname == "subagenthandback":
        verb = "Reported back"
        category = "agent"
        msg = str(d.get("summary") or d.get("message") or d.get("status") or "").strip()
        target = _truncate(msg, 80)
        summary = _truncate(msg or "Reported back to main agent", 140)
        headline = _truncate(f"Reported back: {target}" if target else "Reported back", 120)
        input_preview = json.dumps(d, ensure_ascii=False)

    elif "screenshot" in lname or "screen_capture" in lname:
        verb = "Captured screen"
        category = "image"
        target = str(d.get("title") or d.get("window") or d.get("path") or "")
        summary = f"Captured screen{': ' + _truncate(target, 60) if target else ''}"
        headline = summary
        input_preview = json.dumps(d, ensure_ascii=False)

    else:
        for val in d.values():
            if isinstance(val, str) and val.strip():
                target = _truncate(val.strip().splitlines()[0], 80)
                break
        summary = _truncate(f"{raw_name}: {target}" if target else raw_name, 140)
        headline = summary
        try:
            input_preview = json.dumps(d, ensure_ascii=False)
        except Exception:
            input_preview = str(inp)

    return {
        "verb": verb,
        "category": category,
        "filename": filename,
        "target": target,
        "summary": summary,
        "headline": headline,
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "input_preview": _truncate(input_preview, 2000),
        "_raw_file_path": raw_file_path,
    }


def _active_tool_status_text(tool_name: str, target: str) -> str:
    lname = (tool_name or "").lower()
    base = _basename(target) if target else ""
    if lname == "read":
        if _is_safe_image_path(target):
            return _truncate(f"Viewing {base}" if base else "Viewing image", 32)
        return _truncate(f"Reading {base}" if base else "Reading file", 32)
    if lname in ("edit", "multiedit", "notebookedit") or "multi_edit" in lname:
        return _truncate(f"Editing {base}" if base else "Editing file", 32)
    if lname == "write":
        return _truncate(f"Writing {base}" if base else "Writing file", 32)
    if lname in ("bash", "powershell", "shell", "run_command"):
        return "Running command"
    if lname in ("grep", "glob"):
        return "Searching files"
    if lname == "workflow":
        return "Running workflow"
    if lname in ("agent", "task"):
        return "Running subagent"
    if "screenshot" in lname or "screen_capture" in lname:
        return "Capturing screen"
    return _truncate(f"Using {tool_name}" if tool_name else "Running tool", 32)


class _ImageStore:
    """Thread-safe bounded LRU store for transcript base64 images + allowlisted local files."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lru: collections.OrderedDict[str, Tuple[bytes, str]] = collections.OrderedDict()
        self._lru_bytes: int = 0
        self._files: collections.OrderedDict[str, Tuple[Path, str]] = collections.OrderedDict()

    def register_base64(
        self,
        b64_data: str,
        media_type: str,
        filename: str = "",
        alt: str = "",
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        clean_mt = (media_type or "").split(";", 1)[0].strip().lower()
        if clean_mt not in _SAFE_MEDIA_TYPES:
            return None
        if not isinstance(b64_data, str) or not b64_data:
            return None
        try:
            raw = base64.b64decode(b64_data, validate=False)
        except Exception:
            return None
        if not raw or len(raw) > _MAX_LOCAL_FILE_BYTES:
            return None

        img_id = hashlib.sha256(raw).hexdigest()[:16]
        if width is None or height is None:
            sw, sh = _sniff_image_dimensions(raw, clean_mt)
            if width is None:
                width = sw
            if height is None:
                height = sh

        with self._lock:
            if img_id in self._lru:
                self._lru.move_to_end(img_id)
            else:
                self._lru[img_id] = (raw, clean_mt)
                self._lru_bytes += len(raw)
                while len(self._lru) > _MAX_LRU_ITEMS or (
                    self._lru_bytes > _MAX_LRU_BYTES and len(self._lru) > 1
                ):
                    _old_k, (old_b, _old_mt) = self._lru.popitem(last=False)
                    self._lru_bytes -= len(old_b)

        ext = _EXT_FOR_MEDIA.get(clean_mt, "png")
        fname = _basename(filename) if filename else f"image-{img_id[:6]}.{ext}"
        return {
            "id": img_id,
            "url": f"/api/claude/image?id={img_id}",
            "media_type": clean_mt,
            "filename": fname,
            "alt": alt or fname,
            "source_kind": "base64",
            "width": int(width) if isinstance(width, (int, float)) and width > 0 else None,
            "height": int(height) if isinstance(height, (int, float)) and height > 0 else None,
        }

    def register_local_file(self, file_path: str) -> Optional[Dict[str, Any]]:
        if not isinstance(file_path, str) or not file_path.strip():
            return None
        ext = Path(file_path).suffix.lower()
        media_type = _SAFE_IMAGE_EXTS.get(ext)
        if not media_type:
            return None
        try:
            resolved = Path(file_path).resolve()
            if not resolved.is_file():
                return None
            st = resolved.stat()
            if st.st_size <= 0 or st.st_size > _MAX_LOCAL_FILE_BYTES:
                return None
        except OSError:
            return None

        img_id = hashlib.sha256(f"file:{str(resolved)}".encode("utf-8")).hexdigest()[:16]
        width: Optional[int] = None
        height: Optional[int] = None
        try:
            with resolved.open("rb") as fh:
                hdr = fh.read(32)
            width, height = _sniff_image_dimensions(hdr, media_type)
        except OSError:
            pass

        with self._lock:
            self._files[img_id] = (resolved, media_type)
            self._files.move_to_end(img_id)
            while len(self._files) > _MAX_FILE_MAP_ITEMS:
                self._files.popitem(last=False)

        fname = resolved.name
        return {
            "id": img_id,
            "url": f"/api/claude/image?id={img_id}",
            "media_type": media_type,
            "filename": fname,
            "alt": fname,
            "source_kind": "file",
            "width": width,
            "height": height,
        }

    def get(self, image_id: str) -> Optional[Tuple[bytes, str]]:
        """Lookup strictly by validated 16-hex opaque ID (zero filesystem traversal)."""
        if not isinstance(image_id, str) or not _IMAGE_ID_RE.match(image_id):
            return None
        with self._lock:
            hit = self._lru.get(image_id)
            if hit is not None:
                self._lru.move_to_end(image_id)
                return hit
            file_hit = self._files.get(image_id)
            if file_hit is not None:
                self._files.move_to_end(image_id)
        if file_hit is not None:
            path, media_type = file_hit
            try:
                if not path.is_file():
                    return None
                st = path.stat()
                if st.st_size <= 0 or st.st_size > _MAX_LOCAL_FILE_BYTES:
                    return None
                return path.read_bytes(), media_type
            except OSError:
                return None
        return None


class _AssistantTurn:
    """Aggregated assistant turn merged across all JSONL lines sharing message.id."""

    __slots__ = (
        "turn_id",
        "seq",
        "first_ts",
        "last_ts",
        "ts_iso",
        "request_ref",
        "thinking_parts",
        "text_parts",
        "tools",
        "tool_ids",
        "first_ms",
        "sum_think_ms",
        "sum_tool_ms",
        "stop_reason",
        "input_tokens",
        "cache_read_tokens",
        "cache_creation_tokens",
        "output_tokens",
        "thinking_tokens_reported",
        "row_count",
    )

    def __init__(self, turn_id: str, seq: int, ts_epoch: Optional[float], ts_iso: str) -> None:
        self.turn_id = turn_id
        self.seq = seq
        self.first_ts = ts_epoch
        self.last_ts = ts_epoch
        self.ts_iso = ts_iso
        self.request_ref: Optional[str] = None
        self.thinking_parts: List[str] = []
        self.text_parts: List[str] = []
        self.tools: List[Dict[str, Any]] = []
        self.tool_ids: Set[str] = set()
        self.first_ms: float = 0.0
        self.sum_think_ms: float = 0.0
        self.sum_tool_ms: float = 0.0
        self.stop_reason: Optional[str] = None
        self.input_tokens: int = 0
        self.cache_read_tokens: int = 0
        self.cache_creation_tokens: int = 0
        self.output_tokens: int = 0
        self.thinking_tokens_reported: int = 0
        self.row_count: int = 0

    @property
    def context_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_creation_tokens

    def decode_ms_and_tps(self) -> Tuple[float, Optional[float]]:
        span_ms = 0.0
        if self.first_ts is not None and self.last_ts is not None and self.last_ts >= self.first_ts:
            span_ms = (self.last_ts - self.first_ts) * 1000.0
        decode_ms = max(self.sum_think_ms + self.sum_tool_ms, self.first_ms + span_ms)
        if decode_ms >= 50.0 and self.output_tokens >= 5:
            cand = self.output_tokens / (decode_ms / 1000.0)
            if cand < 2500.0:
                return decode_ms, round(cand, 1)
        return decode_ms, None


class _AgentFileState:
    """Incrementally parsed state for a single Claude Code JSONL file (main or subagent)."""

    def __init__(self, path: Path, image_store: _ImageStore) -> None:
        self.path = path
        self._image_store = image_store
        self.mtime_ns: int = -1
        self.size: int = -1
        self.byte_offset: int = 0
        self.reset()

    def reset(self) -> None:
        self.byte_offset = 0
        self.seq_counter = 0
        self.cwd = ""
        self.ai_title = ""
        self.first_user_snippet = ""
        self.first_ts: Optional[float] = None
        self.last_ts: Optional[float] = None
        self.turns: Dict[str, _AssistantTurn] = {}
        self.turn_order: List[str] = []
        self.tool_by_id: Dict[str, Dict[str, Any]] = {}
        self.tool_ts_by_id: Dict[str, float] = {}
        self.resolved_tool_ids: Set[str] = set()
        self.api_requests: Dict[str, float] = {}
        self.resolved_request_refs: Set[str] = set()
        self.latest_resolved_req_ts: float = 0.0
        self.compaction_count: int = 0
        self.workflow_calls: List[Dict[str, Any]] = []
        self.file_events: Dict[str, Dict[str, Any]] = {}
        self.plan_candidates: List[Tuple[int, float, str, str]] = []
        # Raw timeline entries: tuples of (ts_epoch, seq, kind, payload)
        self.timeline: List[Tuple[float, int, str, Any]] = []

    def refresh(self) -> bool:
        """Incrementally parse newly appended JSONL lines if file stat changed."""
        try:
            st = self.path.stat()
        except OSError:
            return False

        if st.st_mtime_ns == self.mtime_ns and st.st_size == self.size:
            return False

        if st.st_size < self.byte_offset:
            self.reset()

        try:
            with self.path.open("rb") as fh:
                fh.seek(self.byte_offset)
                chunk = fh.read()
        except OSError:
            return False

        if not chunk:
            self.mtime_ns = st.st_mtime_ns
            self.size = st.st_size
            return False

        # Only consume up to the last newline so partial writes stay buffered for next poll
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1:
            try:
                line_str = chunk.decode("utf-8", errors="replace").strip()
                if line_str:
                    obj = json.loads(line_str)
                    if isinstance(obj, dict):
                        self._ingest_record(obj)
                        self.byte_offset += len(chunk)
            except Exception:
                pass
            self.mtime_ns = st.st_mtime_ns
            self.size = st.st_size
            return True

        consumed = chunk[: last_nl + 1]
        self.byte_offset += len(consumed)
        for raw_line in consumed.splitlines():
            if not raw_line:
                continue
            try:
                obj = json.loads(raw_line.decode("utf-8", errors="replace"))
            except Exception:
                continue
            if isinstance(obj, dict):
                self._ingest_record(obj)

        self.mtime_ns = st.st_mtime_ns
        self.size = st.st_size
        return True

    def _note_ts(self, ts_epoch: Optional[float]) -> float:
        if ts_epoch is not None:
            if self.first_ts is None or ts_epoch < self.first_ts:
                self.first_ts = ts_epoch
            if self.last_ts is None or ts_epoch > self.last_ts:
                self.last_ts = ts_epoch
            return ts_epoch
        return self.last_ts or 0.0

    def _extract_images_from_blocks(
        self,
        blocks: Any,
        default_filename: str = "",
        dims_hint: Tuple[Optional[int], Optional[int]] = (None, None),
    ) -> List[Dict[str, Any]]:
        if not isinstance(blocks, list):
            return []
        found: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()
        hint_w, hint_h = dims_hint
        for block in blocks:
            if not isinstance(block, dict) or block.get("type") != "image":
                continue
            src = block.get("source")
            if not isinstance(src, dict) or src.get("type") != "base64":
                continue
            desc = self._image_store.register_base64(
                str(src.get("data") or ""),
                str(src.get("media_type") or ""),
                filename=default_filename,
                width=hint_w if not found else None,
                height=hint_h if not found else None,
            )
            if desc and desc["id"] not in seen_ids:
                seen_ids.add(desc["id"])
                found.append(desc)
        return found

    def _ingest_record(self, obj: Dict[str, Any]) -> None:
        rtype = obj.get("type")
        if not self.cwd:
            cwd_val = obj.get("cwd")
            if isinstance(cwd_val, str) and cwd_val.strip():
                self.cwd = cwd_val.strip()

        if rtype == "ai-title":
            title = obj.get("aiTitle")
            if isinstance(title, str) and title.strip():
                self.ai_title = title.strip()
            return

        if rtype in _SKIP_TYPES:
            return

        ts_iso = str(obj.get("timestamp") or "")
        ts_epoch = _parse_iso_ts(ts_iso)
        eff_ts = self._note_ts(ts_epoch)

        if rtype == "api-request":
            req_id = obj.get("id")
            if isinstance(req_id, str) and req_id:
                self.api_requests[req_id] = eff_ts or time.time()
            return

        if rtype == "system":
            if obj.get("subtype") == "compact_boundary":
                self.compaction_count += 1
                cm = obj.get("compactMetadata") or {}
                pre = int(cm.get("preTokens") or 0)
                post = int(cm.get("postTokens") or 0)
                dropped = int(cm.get("cumulativeDroppedTokens") or max(0, pre - post))
                dur_ms = int(cm.get("durationMs") or 0)
                self.seq_counter += 1
                self.timeline.append(
                    (
                        eff_ts,
                        self.seq_counter,
                        "compaction",
                        {
                            "id": str(obj.get("uuid") or f"compact-{self.seq_counter}"),
                            "ts": ts_iso,
                            "trigger": str(cm.get("trigger") or "auto"),
                            "pre_tokens": pre,
                            "post_tokens": post,
                            "dropped_tokens": dropped,
                            "duration_ms": dur_ms,
                        },
                    )
                )
            return

        if rtype == "user":
            msg = obj.get("message") or {}
            content = msg.get("content")

            # Optional dimensions metadata on toolUseResult for image reads
            tur = obj.get("toolUseResult") if isinstance(obj.get("toolUseResult"), dict) else {}
            tur_file = tur.get("file") if isinstance(tur.get("file"), dict) else {}
            tur_dims = tur_file.get("dimensions") if isinstance(tur_file.get("dimensions"), dict) else {}
            dims_hint: Tuple[Optional[int], Optional[int]] = (
                tur_dims.get("displayWidth") or tur_dims.get("originalWidth"),
                tur_dims.get("displayHeight") or tur_dims.get("originalHeight"),
            )

            has_non_tool_block = False
            user_text_parts: List[str] = []
            user_images: List[Dict[str, Any]] = []

            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        tid = str(block.get("tool_use_id") or "")
                        if tid:
                            self.resolved_tool_ids.add(tid)
                            tool = self.tool_by_id.get(tid)
                            if tool is not None:
                                bcontent = block.get("content")
                                is_err = bool(block.get("is_error", False))
                                tool["is_error"] = is_err
                                tool["status"] = "error" if is_err else "ok"

                                tr_imgs = self._extract_images_from_blocks(
                                    bcontent,
                                    default_filename=tool.get("filename") or "",
                                    dims_hint=dims_hint,
                                )
                                res_text = _extract_block_text(
                                    bcontent, include_image_placeholder=False
                                ).strip()

                                if tr_imgs:
                                    # Prefer decoded base64 blocks over any local-file fallback
                                    tool["images"] = tr_imgs
                                    tool["category"] = "image"
                                    if tool["name"].lower() == "read":
                                        fname = tool.get("filename") or tr_imgs[0]["filename"]
                                        tool["verb"] = "Viewed image"
                                        tool["headline"] = f"Viewed image {_basename(fname) or fname}"
                                        tool["summary"] = tool["headline"]
                                    meta_bits = [f"Image · {tr_imgs[0]['media_type']}"]
                                    if tr_imgs[0].get("width") and tr_imgs[0].get("height"):
                                        meta_bits.append(f"{tr_imgs[0]['width']}×{tr_imgs[0]['height']}")
                                    if len(tr_imgs) > 1:
                                        meta_bits.append(f"{len(tr_imgs)} images")
                                    meta_str = " · ".join(meta_bits)
                                    tool["result_preview"] = _truncate(
                                        f"{meta_str}\n{res_text}" if res_text else meta_str,
                                        2000,
                                    )
                                else:
                                    tool["result_preview"] = _truncate(res_text, 2000)
                    elif isinstance(block, dict) and block.get("type") == "image":
                        has_non_tool_block = True
                        imgs = self._extract_images_from_blocks([block])
                        if imgs:
                            user_images.extend(imgs)
                        else:
                            user_text_parts.append("[Image attached]")
                    else:
                        has_non_tool_block = True
                        txt = _extract_block_text([block] if isinstance(block, dict) else block)
                        if txt:
                            user_text_parts.append(txt)
            elif isinstance(content, str):
                has_non_tool_block = True
                user_text_parts.append(content)

            if not has_non_tool_block:
                return
            if obj.get("isMeta") or obj.get("isCompactSummary") or obj.get("isVisibleInTranscriptOnly"):
                return

            raw_text = "\n".join(user_text_parts).strip()
            if raw_text and _LOCAL_CMD_RE.match(raw_text) and not user_images:
                return

            cleaned = _clean_user_text(raw_text) if raw_text else ""
            if not cleaned and not user_images:
                return
            if cleaned and _LOCAL_CMD_RE.match(cleaned) and not user_images:
                return

            if not self.first_user_snippet:
                if cleaned:
                    cand_title = _clean_session_title(cleaned)
                    if cand_title:
                        self.first_user_snippet = cand_title
                elif user_images:
                    self.first_user_snippet = f"Image: {user_images[0]['filename']}"

            self.seq_counter += 1
            char_count = len(cleaned)
            self.timeline.append(
                (
                    eff_ts,
                    self.seq_counter,
                    "user",
                    {
                        "id": str(obj.get("uuid") or f"user-{self.seq_counter}"),
                        "ts": ts_iso,
                        "text": cleaned[:8000],
                        "truncated": char_count > 8000,
                        "char_count": char_count,
                        "images": user_images,
                    },
                )
            )
            return

        if rtype == "assistant":
            msg = obj.get("message") or {}
            msg_id = str(msg.get("id") or obj.get("uuid") or f"asst-{self.seq_counter + 1}")
            turn = self.turns.get(msg_id)
            if turn is None:
                self.seq_counter += 1
                turn = _AssistantTurn(msg_id, self.seq_counter, ts_epoch, ts_iso)
                self.turns[msg_id] = turn
                self.turn_order.append(msg_id)
                self.timeline.append((eff_ts, turn.seq, "assistant", turn))
            else:
                if ts_epoch is not None:
                    if turn.first_ts is None or ts_epoch < turn.first_ts:
                        turn.first_ts = ts_epoch
                    if turn.last_ts is None or ts_epoch > turn.last_ts:
                        turn.last_ts = ts_epoch
                if not turn.ts_iso and ts_iso:
                    turn.ts_iso = ts_iso

            req_ref = obj.get("requestRef")
            if isinstance(req_ref, str) and req_ref:
                turn.request_ref = req_ref
                self.resolved_request_refs.add(req_ref)
                req_ts = self.api_requests.get(req_ref, eff_ts)
                if req_ts > self.latest_resolved_req_ts:
                    self.latest_resolved_req_ts = req_ts

            think_ms = obj.get("thinkingDurationMs")
            tool_ms = obj.get("toolInputStreamMs")
            if isinstance(think_ms, (int, float)) and think_ms > 0:
                turn.sum_think_ms += float(think_ms)
            if isinstance(tool_ms, (int, float)) and tool_ms > 0:
                turn.sum_tool_ms += float(tool_ms)
            if turn.row_count == 0:
                turn.first_ms = float(
                    (think_ms if isinstance(think_ms, (int, float)) and think_ms > 0 else 0.0)
                    or (tool_ms if isinstance(tool_ms, (int, float)) and tool_ms > 0 else 0.0)
                )
            turn.row_count += 1

            stop_reason = msg.get("stop_reason")
            if stop_reason:
                turn.stop_reason = str(stop_reason)

            usage = msg.get("usage")
            if isinstance(usage, dict):
                turn.input_tokens = int(usage.get("input_tokens") or 0)
                turn.cache_read_tokens = int(usage.get("cache_read_input_tokens") or 0)
                turn.cache_creation_tokens = int(usage.get("cache_creation_input_tokens") or 0)
                out_tok = int(usage.get("output_tokens") or 0)
                if out_tok >= turn.output_tokens:
                    turn.output_tokens = out_tok
                out_det = usage.get("output_tokens_details")
                if isinstance(out_det, dict):
                    t_tok = int(out_det.get("thinking_tokens") or 0)
                    if t_tok > turn.thinking_tokens_reported:
                        turn.thinking_tokens_reported = t_tok

            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "thinking":
                        t_txt = block.get("thinking")
                        if isinstance(t_txt, str) and t_txt.strip():
                            turn.thinking_parts.append(t_txt.strip())
                    elif btype == "text":
                        txt = block.get("text")
                        if isinstance(txt, str) and txt.strip():
                            turn.text_parts.append(txt.strip())
                    elif btype == "tool_use":
                        tid = str(block.get("id") or f"tool-{turn.seq}-{len(turn.tools)}")
                        if tid in turn.tool_ids:
                            continue
                        turn.tool_ids.add(tid)
                        tname = str(block.get("name") or "Tool")
                        tinp = block.get("input")
                        meta = _summarize_tool(tname, tinp)

                        # Fallback local raster image registration for Read on image files
                        tool_images: List[Dict[str, Any]] = []
                        raw_fp = meta.get("_raw_file_path") or ""
                        if tname.lower() == "read" and _is_safe_image_path(raw_fp):
                            local_img = self._image_store.register_local_file(raw_fp)
                            if local_img:
                                tool_images.append(local_img)

                        tool_dict: Dict[str, Any] = {
                            "id": tid,
                            "name": tname,
                            "verb": meta["verb"],
                            "category": meta["category"],
                            "filename": meta["filename"],
                            "target": meta["target"],
                            "summary": meta["summary"],
                            "headline": meta["headline"],
                            "added_lines": meta["added_lines"],
                            "removed_lines": meta["removed_lines"],
                            "input_preview": meta["input_preview"],
                            "result_preview": "",
                            "status": "running",
                            "is_error": False,
                            "images": tool_images,
                        }
                        turn.tools.append(tool_dict)
                        self.tool_by_id[tid] = tool_dict
                        self.tool_ts_by_id[tid] = eff_ts

                        # Record file-change telemetry, bounded unified diffs, and plan candidates incrementally
                        lname = tname.lower()
                        if raw_fp and lname in ("read", "write", "edit", "multiedit", "notebookedit") or (
                            raw_fp and "multi_edit" in lname
                        ):
                            fkey = _norm_path_key(raw_fp)
                            ev = self.file_events.get(fkey)
                            action = "created" if lname == "write" else ("read" if lname == "read" else "edited")
                            diff_str = ""
                            if isinstance(tinp, dict):
                                lbl = _short_path(raw_fp) or _basename(raw_fp)
                                if lname == "edit":
                                    diff_str = _make_unified_diff(
                                        str(tinp.get("old_string") or ""),
                                        str(tinp.get("new_string") or ""),
                                        lbl,
                                        is_create=False,
                                    )
                                elif lname == "multiedit" or "multi_edit" in lname:
                                    parts_d: List[str] = []
                                    for ed in (tinp.get("edits") if isinstance(tinp.get("edits"), list) else []):
                                        if isinstance(ed, dict):
                                            dpart = _make_unified_diff(
                                                str(ed.get("old_string") or ""),
                                                str(ed.get("new_string") or ""),
                                                lbl,
                                                is_create=False,
                                            )
                                            if dpart:
                                                parts_d.append(dpart)
                                    diff_str = _truncate("\n".join(parts_d), _MAX_DIFF_PREVIEW_CHARS)
                                elif lname == "write":
                                    diff_str = _make_unified_diff(
                                        "",
                                        str(tinp.get("content") or ""),
                                        lbl,
                                        is_create=True,
                                    )
                            add_n = int(meta["added_lines"] or 0)
                            rem_n = int(meta["removed_lines"] or 0)
                            if ev is None:
                                self.file_events[fkey] = {
                                    "path": raw_fp,
                                    "filename": _basename(raw_fp),
                                    "action": action,
                                    "added_lines": add_n,
                                    "removed_lines": rem_n,
                                    "edit_count": 0 if action == "read" else 1,
                                    "updated_at": eff_ts,
                                    "diff_preview": diff_str,
                                }
                            else:
                                if action == "created" or (action == "edited" and ev["action"] == "read"):
                                    ev["action"] = action
                                ev["added_lines"] += add_n
                                ev["removed_lines"] += rem_n
                                if action != "read":
                                    ev["edit_count"] += 1
                                if eff_ts >= ev["updated_at"]:
                                    ev["updated_at"] = eff_ts
                                if diff_str:
                                    if ev["diff_preview"] and len(ev["diff_preview"]) + len(diff_str) + 2 <= _MAX_DIFF_PREVIEW_CHARS:
                                        ev["diff_preview"] = ev["diff_preview"] + "\n" + diff_str
                                    else:
                                        ev["diff_preview"] = diff_str

                            if _is_claude_plan_path(raw_fp):
                                self.plan_candidates.append((1, eff_ts, raw_fp, ""))
                            elif _basename(raw_fp).upper() in _PLAN_BASENAMES:
                                self.plan_candidates.append((2, eff_ts, raw_fp, ""))

                        if lname == "exitplanmode" and isinstance(tinp, dict):
                            p_md = str(tinp.get("plan") or tinp.get("planContent") or "").strip()
                            if p_md:
                                self.plan_candidates.append((1, eff_ts, "Plan Mode", p_md[:_MAX_PLAN_CHARS]))

                        if tname == "Workflow" and isinstance(tinp, dict):
                            wf_name, wf_desc = _parse_workflow_script(str(tinp.get("script") or ""))
                            self.seq_counter += 1
                            wf_entry = {
                                "id": f"wf-call-{tid}",
                                "tool_use_id": tid,
                                "ts": ts_iso,
                                "ts_epoch": eff_ts,
                                "name": wf_name or "Workflow",
                                "description": wf_desc,
                            }
                            self.workflow_calls.append(wf_entry)
                            self.timeline.append((eff_ts, self.seq_counter, "workflow", wf_entry))

    def get_pending_request(self, now: float) -> Optional[Tuple[str, float]]:
        """Return (req_id, req_ts) if this agent has a genuinely pending API request."""
        best: Optional[Tuple[str, float]] = None
        for req_id, req_ts in self.api_requests.items():
            if req_id in self.resolved_request_refs:
                continue
            if req_ts + 2.0 < self.latest_resolved_req_ts:
                continue
            if (now - req_ts) > 600.0:
                continue
            if best is None or req_ts > best[1]:
                best = (req_id, req_ts)
        return best

    def get_active_tool(self, now: float) -> Optional[Tuple[str, str]]:
        """Return (tool_name, target) if there is an unresolved recent tool_use (<120s)."""
        for turn_id in reversed(self.turn_order[-3:]):
            turn = self.turns[turn_id]
            for tool in reversed(turn.tools):
                tid = tool["id"]
                if tid in self.resolved_tool_ids:
                    continue
                t_ts = self.tool_ts_by_id.get(tid, 0.0)
                if t_ts > 0 and (now - t_ts) < 120.0:
                    return tool["name"], tool["target"]
        return None

    def compute_metrics(self) -> Dict[str, Any]:
        """Compute aggregate token and speed metrics across grouped assistant turns."""
        total_input = 0
        total_cache_read = 0
        total_output = 0
        tool_calls = 0
        timed_out = 0
        timed_ms = 0.0
        active_work_ms = 0.0
        peak_tps = 0.0
        last_context = 0
        last_stop_reason: Optional[str] = None

        for turn_id in self.turn_order:
            t = self.turns[turn_id]
            total_input += t.input_tokens + t.cache_creation_tokens
            total_cache_read += t.cache_read_tokens
            total_output += t.output_tokens
            tool_calls += len(t.tools)
            if t.context_tokens > 0:
                last_context = t.context_tokens
            if t.stop_reason:
                last_stop_reason = t.stop_reason

            dec_ms, tps = t.decode_ms_and_tps()
            if dec_ms > 0.0:
                active_work_ms += min(dec_ms, 1_800_000.0)
            if tps is not None:
                timed_out += t.output_tokens
                timed_ms += dec_ms
                if tps > peak_tps:
                    peak_tps = tps

        avg_tps = round(timed_out / (timed_ms / 1000.0), 1) if timed_ms > 0 else 0.0
        denom = total_input + total_cache_read
        cache_hit_pct = round((total_cache_read / denom) * 100.0, 1) if denom > 0 else 0.0
        elapsed_s = 0
        if self.first_ts is not None and self.last_ts is not None and self.last_ts >= self.first_ts:
            elapsed_s = int(round(self.last_ts - self.first_ts))

        return {
            "turns": len(self.turn_order),
            "tool_calls": tool_calls,
            "context_tokens": last_context,
            "input_tokens": total_input,
            "cache_read_tokens": total_cache_read,
            "cache_hit_pct": cache_hit_pct,
            "output_tokens": total_output,
            "avg_tps": avg_tps,
            "peak_tps": round(peak_tps, 1),
            "speed_source": "measured" if avg_tps > 0 else "none",
            "elapsed_s": elapsed_s,
            "active_work_s": int(round(active_work_ms / 1000.0)),
            "active_work_ms": active_work_ms,
            "last_stop_reason": last_stop_reason,
        }


class ClaudeMonitor:
    """Thread-safe read-only monitor for Claude Code sessions, subagents, images, and chat streams."""

    def __init__(self, projects_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        if projects_dir is not None:
            self.projects_dir = Path(projects_dir)
        else:
            env_dir = os.environ.get("CLAUDE_PROJECTS_DIR", "").strip()
            self.projects_dir = Path(env_dir) if env_dir else (Path.home() / ".claude" / "projects")
        self._image_store = _ImageStore()
        self._file_cache: Dict[str, _AgentFileState] = {}
        self._json_cache: Dict[str, Tuple[int, int, Any]] = {}
        self._plan_cache: Dict[str, Tuple[int, int, str]] = {}
        self._light_summary_cache: Dict[str, Tuple[Tuple[Any, ...], Dict[str, Any]]] = {}
        self._scan_ts: float = 0.0
        self._discovered: List[Dict[str, Any]] = []

    def get_image(self, image_id: str) -> Optional[Tuple[bytes, str]]:
        """Safely retrieve (raw_bytes, media_type) for an allowlisted 16-hex image ID."""
        return self._image_store.get(image_id)

    def _read_cached_meta(self, path: Path) -> Dict[str, Any]:
        key = str(path)
        try:
            st = path.stat()
        except OSError:
            return {}
        cached = self._json_cache.get(key)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        self._json_cache[key] = (st.st_mtime_ns, st.st_size, data)
        return data

    def _read_cached_journal(self, path: Path) -> List[Dict[str, Any]]:
        key = str(path)
        try:
            st = path.stat()
        except OSError:
            return []
        cached = self._json_cache.get(key)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        entries: List[Dict[str, Any]] = []
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        entries.append(obj)
                except Exception:
                    continue
        except OSError:
            pass
        self._json_cache[key] = (st.st_mtime_ns, st.st_size, entries)
        return entries

    def _get_file_state(self, path: Path) -> _AgentFileState:
        key = str(path)
        state = self._file_cache.get(key)
        if state is None:
            state = _AgentFileState(path, self._image_store)
            self._file_cache[key] = state
        state.refresh()
        return state

    def _discover_sessions(self, force: bool = False) -> List[Dict[str, Any]]:
        now = time.time()
        if not force and (now - self._scan_ts) < 2.5 and self._discovered:
            return self._discovered

        if not self.projects_dir.is_dir():
            self._discovered = []
            self._scan_ts = now
            return []

        found: List[Dict[str, Any]] = []
        try:
            proj_dirs = [p for p in self.projects_dir.iterdir() if p.is_dir()]
        except OSError:
            proj_dirs = []

        for proj_dir in proj_dirs:
            try:
                main_files = list(proj_dir.glob("*.jsonl"))
            except OSError:
                continue
            for mf in main_files:
                try:
                    mst = mf.stat()
                except OSError:
                    continue
                if mst.st_size == 0:
                    continue
                latest_mtime = mst.st_mtime
                sub_dir = mf.with_suffix("") / "subagents"
                sub_files: List[Path] = []
                wf_count = 0
                if sub_dir.is_dir():
                    try:
                        for sf in sub_dir.rglob("agent-*.jsonl"):
                            sub_files.append(sf)
                            try:
                                smt = sf.stat().st_mtime
                                if smt > latest_mtime:
                                    latest_mtime = smt
                            except OSError:
                                pass
                        wf_root = sub_dir / "workflows"
                        if wf_root.is_dir():
                            wf_count = sum(1 for d in wf_root.iterdir() if d.is_dir())
                    except OSError:
                        pass

                found.append(
                    {
                        "session_id": mf.stem,
                        "main_path": mf,
                        "main_mtime_ns": mst.st_mtime_ns,
                        "main_size": mst.st_size,
                        "proj_dir_name": proj_dir.name,
                        "sub_dir": sub_dir,
                        "sub_files": sub_files,
                        "wf_count": wf_count,
                        "updated_at": latest_mtime,
                        "scanned_at": now,
                    }
                )

        found.sort(key=lambda x: x["updated_at"], reverse=True)
        self._discovered = found[:25]
        self._scan_ts = now
        return self._discovered

    def _fast_session_summary(self, desc: Dict[str, Any]) -> Dict[str, Any]:
        """Compute a fast O(1)-IO summary for historical sessions without parsing huge JSONLs."""
        sid = desc["session_id"]
        main_path: Path = desc["main_path"]

        if str(main_path) in self._file_cache:
            return self._build_session_data(desc, api_metrics=None)["summary"]

        cache_key = (
            desc.get("main_mtime_ns", 0),
            desc.get("main_size", 0),
            len(desc.get("sub_files") or ()),
            round(float(desc.get("updated_at") or 0.0), 1),
        )
        cached = self._light_summary_cache.get(sid)
        if cached and cached[0] == cache_key:
            now_hit = time.time()
            s_copy = dict(cached[1])
            age_hit = max(0.0, now_hit - float(s_copy.get("updated_at") or 0.0))
            s_copy["status"] = "running" if age_hit < 120.0 else ("idle" if age_hit < 1800.0 else "done")
            s_copy["is_active"] = age_hit < 120.0
            return s_copy

        now = time.time()
        cwd = ""
        ai_title = ""
        first_user = ""
        first_ts: Optional[float] = None
        last_ts: Optional[float] = None
        last_ctx = 0
        est_turns = 0

        try:
            fsize = int(desc.get("main_size") or main_path.stat().st_size)
            head_bytes = b""
            tail_bytes = b""
            with main_path.open("rb") as fh:
                head_bytes = fh.read(min(fsize, 65536))
                if fsize > 65536:
                    tail_read = min(fsize - 65536, 131072)
                    fh.seek(fsize - tail_read)
                    tail_bytes = fh.read(tail_read)
        except OSError:
            head_bytes = b""
            tail_bytes = b""

        def _scan_lines(raw_bytes: bytes, skip_first: bool = False) -> None:
            nonlocal cwd, ai_title, first_user, first_ts, last_ts, last_ctx, est_turns
            lines = raw_bytes.splitlines()
            if skip_first and len(lines) > 1:
                lines = lines[1:]
            for bl in lines:
                if not bl:
                    continue
                try:
                    obj = json.loads(bl.decode("utf-8", errors="replace"))
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                if not cwd and isinstance(obj.get("cwd"), str) and obj["cwd"].strip():
                    cwd = obj["cwd"].strip()
                ts_e = _parse_iso_ts(obj.get("timestamp"))
                if ts_e is not None:
                    if first_ts is None or ts_e < first_ts:
                        first_ts = ts_e
                    if last_ts is None or ts_e > last_ts:
                        last_ts = ts_e
                rt = obj.get("type")
                if rt == "ai-title" and isinstance(obj.get("aiTitle"), str) and obj["aiTitle"].strip():
                    ai_title = obj["aiTitle"].strip()
                elif rt == "user" and not first_user and not obj.get("isMeta") and not obj.get("isCompactSummary"):
                    msg = obj.get("message") or {}
                    txt = _clean_user_text(_extract_block_text(msg.get("content")))
                    if txt and not _LOCAL_CMD_RE.match(txt):
                        cand_title = _clean_session_title(txt)
                        if cand_title:
                            first_user = cand_title
                elif rt == "assistant":
                    est_turns += 1
                    u = (obj.get("message") or {}).get("usage")
                    if isinstance(u, dict):
                        ctx = (
                            int(u.get("input_tokens") or 0)
                            + int(u.get("cache_read_input_tokens") or 0)
                            + int(u.get("cache_creation_input_tokens") or 0)
                        )
                        if ctx > 0:
                            last_ctx = ctx

        if head_bytes:
            _scan_lines(head_bytes, skip_first=False)
        if tail_bytes:
            _scan_lines(tail_bytes, skip_first=True)

        project_name = self._clean_project_name(cwd, desc["proj_dir_name"])
        title = _clean_session_title(ai_title) or _clean_session_title(first_user) or project_name
        updated_at = round(max(float(desc.get("updated_at") or 0.0), last_ts or 0.0), 1)
        elapsed_s = (
            max(0, int(round(last_ts - first_ts)))
            if (first_ts is not None and last_ts is not None and last_ts >= first_ts)
            else 0
        )
        sub_cnt = len(desc.get("sub_files") or ())
        headline = f"Idle · {est_turns} turns" + (f" · {sub_cnt} subagents" if sub_cnt > 0 else "")
        age_s = max(0.0, now - updated_at)
        sess_status = "running" if age_s < 120.0 else ("idle" if age_s < 1800.0 else "done")

        summary = {
            "available": True,
            "session_id": sid,
            "title": title,
            "project_name": project_name,
            "cwd": cwd,
            "status": sess_status,
            "is_active": age_s < 120.0,
            "updated_at": updated_at,
            "elapsed_s": elapsed_s,
            "active_work_s": 0,
            "turns": est_turns,
            "total_turns": est_turns,
            "total_tool_calls": 0,
            "files_changed_count": 0,
            "subagent_count": sub_cnt,
            "active_subagent_count": 0,
            "compaction_count": 0,
            "total_compactions": 0,
            "workflow_count": int(desc.get("wf_count") or 0),
            "active_context_tokens": last_ctx,
            "total_input_tokens": 0,
            "total_cache_read_tokens": 0,
            "total_output_tokens": 0,
            "total_tokens": 0,
            "cache_hit_pct": 0.0,
            "activity_headline": headline,
        }
        self._light_summary_cache[sid] = (cache_key, summary)
        return summary

    @staticmethod
    def _fallback_project_name(proj_dir_name: str) -> str:
        raw = (proj_dir_name or "").strip()
        if not raw:
            return "Workspace"
        if "scratch-workspaces" in raw.lower():
            return "Claude Scratch"
        for pat in (
            r"^[A-Za-z]--Users-[^-]+-(?:Documents|Desktop|Projects|Downloads)-(.+)$",
            r"^[A-Za-z]--Program-Files(?:--x86)?--Steam-steamapps-common-(.+)$",
            r"^[A-Za-z]--Users-[^-]+-(.+)$",
            r"^[A-Za-z]--(.+)$",
        ):
            m = re.match(pat, raw)
            if m and m.group(1).strip("- "):
                return m.group(1).strip("- ")
        if re.match(r"^[A-Za-z]--Users-[^-]+$", raw):
            return "Home"
        parts = [p for p in raw.split("-") if p]
        return parts[-1] if parts else "Workspace"

    @classmethod
    def _clean_project_name(cls, cwd: str, proj_dir_name: str) -> str:
        if cwd:
            if "scratch-workspaces" in cwd.replace("\\", "/").lower():
                return "Claude Scratch"
            name = Path(cwd).name.strip()
            if name:
                return name
        return cls._fallback_project_name(proj_dir_name)

    @staticmethod
    def _build_activity_headline(
        sorted_agents: List[Dict[str, Any]],
        running_agent_ids: List[str],
        basalt_queued: int,
        total_turns: int,
        subagent_count: int,
    ) -> str:
        queued_agents = [a for a in sorted_agents if a["state"] == "queued"]
        queued_total = max(basalt_queued, len(queued_agents))

        running_set = set(running_agent_ids)
        running_agents = [a for a in sorted_agents if a["id"] in running_set]
        if len(running_agents) >= 2:
            names = [a.get("short_label") or a["label"] for a in running_agents[:3]]
            names_str = " + ".join(names)
            if len(running_agents) > 3:
                names_str += f" +{len(running_agents) - 3}"
            total_live = sum(float(a.get("live_tps") or 0.0) for a in running_agents)
            bits = [f"{len(running_agents)} agents running: {names_str}"]
            if total_live > 0:
                bits.append(f"{total_live:.0f} tok/s total")
            if queued_total > 0:
                bits.append(f"{queued_total} queued")
            return " · ".join(bits)

        running_agent = running_agents[0] if running_agents else None
        if running_agent is not None:
            lbl = running_agent["label"]
            st = running_agent["state"]
            if st == "thinking":
                action = f"{lbl} is thinking"
            elif st == "prefill":
                ctx = int(running_agent.get("context_tokens") or 0)
                ctx_str = f" {round(ctx / 1000)}K context" if ctx >= 1000 else " prompt"
                action = f"{lbl} is reading{ctx_str}"
            elif running_agent.get("active_tool"):
                action = f"{lbl} is calling {running_agent['active_tool']}"
            else:
                action = f"{lbl} is writing"
            bits = [action]
            if float(running_agent.get("live_tps") or 0.0) > 0:
                bits.append(f"{float(running_agent['live_tps']):.0f} tok/s")
            if queued_total > 0:
                bits.append(f"{queued_total} queued")
            return " · ".join(bits)

        tool_agent = next((a for a in sorted_agents if a["state"] == "tool_use"), None)
        if tool_agent is not None:
            st_txt = (tool_agent.get("status_text") or "running a tool").strip()
            action = f"{tool_agent['label']} is {st_txt[0].lower() + st_txt[1:]}" if st_txt else f"{tool_agent['label']} is working"
            bits = [action]
            if queued_total > 0:
                bits.append(f"{queued_total} queued")
            return " · ".join(bits)

        if queued_total > 0:
            noun = "agent" if queued_total == 1 else "agents"
            return f"{queued_total} {noun} queued for Basalt"

        bits = ["Idle", f"{total_turns} turns completed"]
        if subagent_count > 0:
            bits.append(f"{subagent_count} subagents")
        return " · ".join(bits)

    def _build_session_data(
        self,
        desc: Dict[str, Any],
        api_metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Parse/refresh one session (Main + Subagents + Workflows) and correlate live state."""
        now = time.time()
        main_path: Path = desc["main_path"]
        sub_dir: Path = desc["sub_dir"]
        main_state = self._get_file_state(main_path)

        sub_files: List[Path] = []
        journal_map: Dict[str, Dict[str, Any]] = {}
        workflows_by_id: Dict[str, Dict[str, Any]] = {}

        if sub_dir.is_dir():
            try:
                sub_files = list(sub_dir.rglob("agent-*.jsonl"))
            except OSError:
                sub_files = list(desc.get("sub_files") or [])

            wf_root = sub_dir / "workflows"
            if wf_root.is_dir():
                try:
                    wf_dirs = sorted(
                        [d for d in wf_root.iterdir() if d.is_dir()],
                        key=lambda d: d.stat().st_mtime,
                    )
                except OSError:
                    wf_dirs = []
                for idx, wf_dir in enumerate(wf_dirs):
                    wf_id = wf_dir.name
                    j_entries = self._read_cached_journal(wf_dir / "journal.jsonl")
                    wf_phase = ""
                    for je in j_entries:
                        if je.get("type") == "started" and je.get("agentId"):
                            aid = str(je["agentId"])
                            journal_map[aid] = {
                                "workflow_id": wf_id,
                                "label": str(je.get("label") or ""),
                                "phase": str(je.get("phase") or ""),
                            }
                            if je.get("phase"):
                                wf_phase = str(je.get("phase"))
                    wf_call = main_state.workflow_calls[idx] if idx < len(main_state.workflow_calls) else None
                    wf_name = (wf_call["name"] if wf_call else "") or wf_id
                    workflows_by_id[wf_id] = {
                        "id": wf_id,
                        "name": wf_name,
                        "phase": wf_phase or "Active",
                        "agent_ids": [],
                        "count": 0,
                        "_description": wf_call["description"] if wf_call else "",
                        "_tool_use_id": wf_call["tool_use_id"] if wf_call else "",
                    }

        raw_agents: List[Dict[str, Any]] = []
        try:
            main_mtime = main_path.stat().st_mtime
        except OSError:
            main_mtime = desc["updated_at"]

        raw_agents.append(
            {
                "id": "main",
                "label": "Main",
                "role": "main",
                "workflow_id": None,
                "workflow_phase": None,
                "state_obj": main_state,
                "file_mtime": main_mtime,
            }
        )

        for sf in sub_files:
            stem = sf.stem
            aid = stem[6:] if stem.startswith("agent-") else stem
            meta = self._read_cached_meta(sf.with_suffix(".meta.json"))
            jinfo = journal_map.get(aid) or {}

            wf_id = jinfo.get("workflow_id")
            if not wf_id:
                parts = sf.parts
                if "workflows" in parts:
                    widx = parts.index("workflows")
                    if widx + 1 < len(parts) - 1:
                        wf_id = parts[widx + 1]

            role = "workflow" if (wf_id or meta.get("agentType") == "workflow-subagent") else "subagent"
            label = (
                jinfo.get("label")
                or str(meta.get("description") or "").strip()
                or str(meta.get("agentType") or "").strip()
                or f"agent-{aid[:8]}"
            )
            wf_phase = jinfo.get("phase") or (str(meta.get("workflowPhase") or "").strip() or None)
            if wf_id and wf_id not in workflows_by_id:
                workflows_by_id[wf_id] = {
                    "id": wf_id,
                    "name": wf_id,
                    "phase": wf_phase or "Active",
                    "agent_ids": [],
                    "count": 0,
                    "_description": "",
                    "_tool_use_id": "",
                }
            if wf_id:
                workflows_by_id[wf_id]["agent_ids"].append(aid)

            st_obj = self._get_file_state(sf)
            try:
                smtime = sf.stat().st_mtime
            except OSError:
                smtime = st_obj.last_ts or main_mtime

            raw_agents.append(
                {
                    "id": aid,
                    "label": label,
                    "role": role,
                    "workflow_id": wf_id,
                    "workflow_phase": wf_phase,
                    "state_obj": st_obj,
                    "file_mtime": smtime,
                }
            )

        pending_list: List[Tuple[str, float, int]] = []
        metrics_by_id: Dict[str, Dict[str, Any]] = {}
        pending_by_id: Dict[str, float] = {}

        for ra in raw_agents:
            aid = ra["id"]
            st_obj: _AgentFileState = ra["state_obj"]
            m = st_obj.compute_metrics()
            metrics_by_id[aid] = m
            pend = st_obj.get_pending_request(now)
            if pend is not None:
                pending_by_id[aid] = pend[1]
                pending_list.append((aid, pend[1], m["context_tokens"]))

        running_slot_by_agent: Dict[str, Dict[str, Any]] = {}
        running_agent_ids: List[str] = []
        live_state_str = ""
        live_phase_str = ""
        basalt_queued = 0

        if api_metrics and api_metrics.get("reachable"):
            live_state_str = str(api_metrics.get("live_state") or "")
            live_phase_str = str(api_metrics.get("phase") or "")
            basalt_queued = int(api_metrics.get("queued_count") or 0)
            raw_active_slots = api_metrics.get("active_slots")
            slots_to_match: List[Dict[str, Any]] = []
            if isinstance(raw_active_slots, list) and raw_active_slots:
                slots_to_match = [s for s in raw_active_slots if isinstance(s, dict)]
            else:
                active_slot = api_metrics.get("active_slot") or {}
                s_state = str(active_slot.get("state") or "")
                if s_state in ("prefill", "decoding") or live_state_str in ("reading", "generating"):
                    slots_to_match = [active_slot]

            if slots_to_match and pending_list:
                unclaimed = list(pending_list)
                # Pass 1: best prompt-token match per active Basalt slot
                unmatched_slots: List[Dict[str, Any]] = []
                for sl in slots_to_match:
                    sp = int(sl.get("prompt_tokens") or 0)
                    best_idx: Optional[int] = None
                    best_diff: Optional[int] = None
                    if sp > 0:
                        tol = max(4000, int(sp * 0.15))
                        for idx, (_aid, _req_ts, ctx_tok) in enumerate(unclaimed):
                            if ctx_tok > 0:
                                diff = abs(ctx_tok - sp)
                                if diff <= tol and (best_diff is None or diff < best_diff):
                                    best_diff = diff
                                    best_idx = idx
                    if best_idx is not None:
                        aid, _req_ts, _ctx = unclaimed.pop(best_idx)
                        running_slot_by_agent[aid] = sl
                        running_agent_ids.append(aid)
                    else:
                        unmatched_slots.append(sl)
                # Pass 2: assign any remaining active slots to oldest unclaimed pending agents (FIFO)
                unclaimed.sort(key=lambda x: x[1])
                for sl in unmatched_slots:
                    if not unclaimed:
                        break
                    aid, _req_ts, _ctx = unclaimed.pop(0)
                    running_slot_by_agent[aid] = sl
                    running_agent_ids.append(aid)

        # Compute FIFO queue rank for queued agents (1 = oldest waiting)
        queued_ordered = sorted(
            [(aid, req_ts) for aid, req_ts in pending_by_id.items() if aid not in running_slot_by_agent],
            key=lambda x: x[1],
        )
        queue_rank_by_id = {aid: idx + 1 for idx, (aid, _ts) in enumerate(queued_ordered)}

        total_out_all = sum(m["output_tokens"] for m in metrics_by_id.values())
        agents_out: List[Dict[str, Any]] = []
        agent_state_map: Dict[str, str] = {}

        for ra in raw_agents:
            aid = ra["id"]
            role = ra["role"]
            label = ra["label"]
            st_obj = ra["state_obj"]
            m = metrics_by_id[aid]
            updated_at = max(ra["file_mtime"], st_obj.last_ts or 0.0)

            state_lbl = "idle"
            active_tool: Optional[str] = None
            active_target: Optional[str] = None
            waited_s = 0.0
            live_tps = 0.0
            speed_source = m["speed_source"]
            ctx_tokens = m["context_tokens"]
            status_text = "Idle"

            matched_slot = running_slot_by_agent.get(aid)
            if matched_slot is not None:
                req_age = max(0.0, now - pending_by_id.get(aid, now))
                sl_state = str(matched_slot.get("state") or "")
                sl_prompt = int(matched_slot.get("prompt_tokens") or 0)
                sl_tok_s = float(matched_slot.get("tok_s") or 0.0)
                is_sole_slot = len(running_slot_by_agent) == 1
                if is_sole_slot and "thinking" in live_phase_str.lower():
                    state_lbl = "thinking"
                    status_text = f"Thinking ({int(req_age)}s)" if req_age >= 1 else "Thinking…"
                elif sl_state == "decoding" or (is_sole_slot and live_state_str == "generating"):
                    state_lbl = "generating"
                    if is_sole_slot and "writing a tool call:" in live_phase_str.lower():
                        active_tool = live_phase_str.split(":", 1)[1].strip() or None
                        status_text = _truncate(f"Calling {active_tool}", 32) if active_tool else "Calling tool"
                    elif sl_tok_s > 0:
                        status_text = f"Writing ({sl_tok_s:.0f} t/s)"
                    else:
                        status_text = "Writing response"
                else:
                    state_lbl = "prefill"
                    ctx_k = f"{round(max(ctx_tokens, sl_prompt) / 1000)}K" if max(ctx_tokens, sl_prompt) >= 1000 else ""
                    status_text = f"Prefilling {ctx_k}".strip() if ctx_k else "Reading prompt"
                if sl_tok_s > 0:
                    live_tps = round(sl_tok_s, 1)
                    speed_source = "live"
                if sl_prompt > ctx_tokens:
                    ctx_tokens = sl_prompt
            elif aid in pending_by_id:
                state_lbl = "queued"
                waited_s = round(max(0.0, now - pending_by_id[aid]), 1)
                rank = queue_rank_by_id.get(aid, 1)
                status_text = f"Queued (#{rank})"
            else:
                act_tool = st_obj.get_active_tool(now)
                if act_tool is not None:
                    state_lbl = "tool_use"
                    active_tool, active_target = act_tool
                    status_text = _active_tool_status_text(active_tool, active_target)
                elif aid == "main":
                    state_lbl = "idle"
                    status_text = "Waiting for input"
                else:
                    is_finished = m["last_stop_reason"] in ("end_turn", "stop_sequence")
                    if is_finished or (now - updated_at) > 180.0:
                        state_lbl = "done"
                        status_text = "Completed"
                    else:
                        state_lbl = "idle"
                        status_text = "Idle"

            agent_state_map[aid] = state_lbl
            token_share = round((m["output_tokens"] / total_out_all) * 100.0, 1) if total_out_all > 0 else 0.0

            agents_out.append(
                {
                    "id": aid,
                    "label": label,
                    "short_label": _short_agent_label(label, role),
                    "avatar_tone": _deterministic_avatar_tone(aid, role),
                    "status_text": status_text,
                    "role": role,
                    "workflow_id": ra["workflow_id"],
                    "workflow_phase": ra["workflow_phase"],
                    "state": state_lbl,
                    "active_tool": active_tool,
                    "active_target": active_target,
                    "waited_s": waited_s,
                    "live_tps": live_tps,
                    "avg_tps": m["avg_tps"],
                    "peak_tps": m["peak_tps"],
                    "speed_source": speed_source,
                    "context_tokens": ctx_tokens,
                    "input_tokens": m["input_tokens"],
                    "cache_read_tokens": m["cache_read_tokens"],
                    "cache_hit_pct": m["cache_hit_pct"],
                    "output_tokens": m["output_tokens"],
                    "token_share_pct": token_share,
                    "turns": m["turns"],
                    "tool_calls": m["tool_calls"],
                    "elapsed_s": m["elapsed_s"],
                    "active_work_s": m["active_work_s"],
                    "updated_at": round(updated_at, 1),
                }
            )

        main_entry = agents_out[0]
        sub_entries = agents_out[1:]
        sub_entries.sort(
            key=lambda a: (_STATE_PRIORITY.get(a["state"], 9), -(a["updated_at"] or 0.0))
        )
        sorted_agents = [main_entry] + sub_entries

        workflows_out: List[Dict[str, Any]] = []
        for wf in workflows_by_id.values():
            workflows_out.append(
                {
                    "id": wf["id"],
                    "name": wf["name"],
                    "phase": wf["phase"],
                    "agent_ids": wf["agent_ids"],
                    "count": len(wf["agent_ids"]),
                }
            )

        cwd = main_state.cwd
        if not cwd:
            for ra in raw_agents[1:]:
                if ra["state_obj"].cwd:
                    cwd = ra["state_obj"].cwd
                    break
        project_name = self._clean_project_name(cwd, desc["proj_dir_name"])
        title = (
            _clean_session_title(main_state.ai_title)
            or _clean_session_title(main_state.first_user_snippet)
            or project_name
        )

        session_updated = max((a["updated_at"] for a in sorted_agents), default=desc["updated_at"])
        first_timestamps = [ra["state_obj"].first_ts for ra in raw_agents if ra["state_obj"].first_ts]
        last_timestamps = [ra["state_obj"].last_ts for ra in raw_agents if ra["state_obj"].last_ts]
        elapsed_s = 0
        if first_timestamps and last_timestamps:
            elapsed_s = max(0, int(round(max(last_timestamps) - min(first_timestamps))))

        active_sub_count = sum(
            1
            for a in sub_entries
            if a["state"] in ("generating", "thinking", "prefill", "tool_use", "queued")
        )
        has_live_work = (
            main_entry["state"] in ("generating", "thinking", "prefill", "tool_use", "queued")
            or active_sub_count > 0
        )
        age_s = max(0.0, now - session_updated)
        is_active = has_live_work or age_s < 120.0
        sess_status = (
            "running"
            if (has_live_work or age_s < 120.0)
            else ("idle" if age_s < 1800.0 else "done")
        )

        active_ctx = main_entry["context_tokens"]
        if running_agent_ids:
            primary_running = running_agent_ids[0]
            for a in sorted_agents:
                if a["id"] == primary_running and a["context_tokens"] > 0:
                    active_ctx = a["context_tokens"]
                    break

        total_turns = sum(a["turns"] for a in sorted_agents)
        total_tool_calls = sum(a["tool_calls"] for a in sorted_agents)
        total_input = sum(a["input_tokens"] for a in sorted_agents)
        total_cache_read = sum(a["cache_read_tokens"] for a in sorted_agents)
        total_tokens = total_input + total_cache_read + total_out_all
        cache_denom = total_input + total_cache_read
        cache_hit_pct = round((total_cache_read / cache_denom) * 100.0, 1) if cache_denom > 0 else 0.0
        total_compactions = sum(ra["state_obj"].compaction_count for ra in raw_agents)
        total_active_ms = sum(float(m.get("active_work_ms") or 0.0) for m in metrics_by_id.values())
        active_work_s = int(round(total_active_ms / 1000.0))
        changed_file_keys: Set[str] = set()
        for ra in raw_agents:
            for fkey, ev in ra["state_obj"].file_events.items():
                if ev.get("action") in ("edited", "created"):
                    changed_file_keys.add(fkey)
        files_changed_count = len(changed_file_keys)

        activity_headline = self._build_activity_headline(
            sorted_agents,
            running_agent_ids,
            basalt_queued,
            total_turns,
            len(sub_entries),
        )

        summary = {
            "available": True,
            "session_id": desc["session_id"],
            "title": title,
            "project_name": project_name,
            "cwd": cwd,
            "status": sess_status,
            "is_active": is_active,
            "updated_at": round(session_updated, 1),
            "elapsed_s": elapsed_s,
            "active_work_s": active_work_s,
            "turns": total_turns,
            "total_turns": total_turns,
            "total_tool_calls": total_tool_calls,
            "files_changed_count": files_changed_count,
            "subagent_count": len(sub_entries),
            "active_subagent_count": active_sub_count,
            "compaction_count": total_compactions,
            "total_compactions": total_compactions,
            "workflow_count": len(workflows_out),
            "active_context_tokens": active_ctx,
            "total_input_tokens": total_input,
            "total_cache_read_tokens": total_cache_read,
            "total_output_tokens": total_out_all,
            "total_tokens": total_tokens,
            "cache_hit_pct": cache_hit_pct,
            "activity_headline": activity_headline,
        }

        return {
            "summary": summary,
            "agents": sorted_agents,
            "workflows": workflows_out,
            "_raw_agents": raw_agents,
            "_workflows_by_id": workflows_by_id,
            "_agent_state_map": agent_state_map,
            "_running_agent_id": running_agent_ids[0] if running_agent_ids else None,
            "_running_agent_ids": running_agent_ids,
        }

    def _serialize_chat_items(
        self,
        session_data: Dict[str, Any],
        agent_filter: str = "all",
        limit: int = 120,
    ) -> Tuple[int, List[Dict[str, Any]]]:
        now = time.time()
        raw_agents: List[Dict[str, Any]] = session_data["_raw_agents"]
        wf_by_id: Dict[str, Dict[str, Any]] = session_data["_workflows_by_id"]
        agent_state_map: Dict[str, str] = session_data["_agent_state_map"]
        running_agent_ids_set = set(session_data.get("_running_agent_ids") or [])
        if not running_agent_ids_set and session_data.get("_running_agent_id"):
            running_agent_ids_set.add(session_data["_running_agent_id"])

        agent_labels = {ra["id"]: ra["label"] for ra in raw_agents}
        wf_by_tool_id = {
            wf["_tool_use_id"]: wf for wf in wf_by_id.values() if wf.get("_tool_use_id")
        }

        merged: List[Tuple[float, int, Dict[str, Any]]] = []
        order_idx = 0

        for ra in raw_agents:
            aid = ra["id"]
            if agent_filter != "all" and aid != agent_filter:
                continue
            alabel = ra["label"]
            st_obj: _AgentFileState = ra["state_obj"]
            last_turn_id = st_obj.turn_order[-1] if st_obj.turn_order else None

            for ts_epoch, _seq, kind, payload in st_obj.timeline:
                order_idx += 1
                if kind == "user":
                    item = {
                        "id": payload["id"],
                        "kind": "user",
                        "ts": payload["ts"],
                        "agent_id": aid,
                        "agent_label": alabel,
                        "text": payload["text"],
                        "truncated": payload["truncated"],
                        "char_count": payload["char_count"],
                        "images": list(payload.get("images") or []),
                    }
                    merged.append((ts_epoch, order_idx, item))
                elif kind == "compaction":
                    item = {
                        "id": payload["id"],
                        "kind": "compaction",
                        "ts": payload["ts"],
                        "agent_id": aid,
                        "agent_label": alabel,
                        "trigger": payload["trigger"],
                        "pre_tokens": payload["pre_tokens"],
                        "post_tokens": payload["post_tokens"],
                        "dropped_tokens": payload["dropped_tokens"],
                        "duration_ms": payload["duration_ms"],
                    }
                    merged.append((ts_epoch, order_idx, item))
                elif kind == "workflow":
                    wf = wf_by_tool_id.get(payload.get("tool_use_id", ""))
                    wf_id = wf["id"] if wf else payload["id"]
                    wf_agents = [
                        {
                            "id": w_aid,
                            "label": agent_labels.get(w_aid, w_aid[:8]),
                            "state": agent_state_map.get(w_aid, "done"),
                        }
                        for w_aid in (wf["agent_ids"] if wf else [])
                    ]
                    item = {
                        "id": payload["id"],
                        "kind": "workflow",
                        "ts": payload["ts"],
                        "agent_id": aid,
                        "agent_label": alabel,
                        "workflow_id": wf_id,
                        "name": payload["name"],
                        "description": payload["description"],
                        "agents": wf_agents,
                    }
                    merged.append((ts_epoch, order_idx, item))
                elif kind == "assistant":
                    turn: _AssistantTurn = payload
                    full_thinking = "\n\n".join(turn.thinking_parts)
                    full_text = "\n\n".join(turn.text_parts)
                    if not full_thinking and not full_text and not turn.tools:
                        continue

                    think_est = (
                        turn.thinking_tokens_reported
                        if turn.thinking_tokens_reported > 0
                        else (len(full_thinking) // 4 if full_thinking else 0)
                    )
                    dec_ms, turn_tps = turn.decode_ms_and_tps()
                    wall_s = (
                        (turn.last_ts - turn.first_ts)
                        if (turn.first_ts is not None and turn.last_ts is not None and turn.last_ts > turn.first_ts)
                        else 0.0
                    )
                    dur_s: Optional[float] = None
                    if wall_s > 0.0 or dec_ms > 0.0 or turn.sum_think_ms > 0.0:
                        dur_s = round(max(wall_s, dec_ms / 1000.0, turn.sum_think_ms / 1000.0), 1)

                    tools_clean: List[Dict[str, Any]] = []
                    has_running_tool = False
                    running_tool_label = ""
                    for t in turn.tools:
                        tid = t["id"]
                        status = t["status"]
                        if status == "running" and tid not in st_obj.resolved_tool_ids:
                            t_ts = st_obj.tool_ts_by_id.get(tid, 0.0)
                            if t_ts <= 0 or (now - t_ts) > 180.0:
                                status = "ok"
                        if status == "running":
                            has_running_tool = True
                            running_tool_label = (
                                t["summary"]
                                if t["category"] == "shell"
                                else (t["target"] or t["summary"] or t["headline"])
                            )
                        tools_clean.append(
                            {
                                "id": tid,
                                "name": t["name"],
                                "verb": t["verb"],
                                "category": t["category"],
                                "filename": t["filename"],
                                "target": t["target"],
                                "summary": t["summary"],
                                "headline": t["headline"],
                                "added_lines": t["added_lines"],
                                "removed_lines": t["removed_lines"],
                                "input_preview": t["input_preview"],
                                "result_preview": t["result_preview"],
                                "status": status,
                                "is_error": t["is_error"],
                                "images": list(t.get("images") or []),
                            }
                        )

                    step_summary = _build_step_summary(tools_clean)

                    is_streaming = (
                        aid in running_agent_ids_set
                        and turn.turn_id == last_turn_id
                        and turn.stop_reason is None
                    ) or (
                        turn.turn_id == last_turn_id
                        and turn.stop_reason is None
                        and turn.last_ts is not None
                        and (now - turn.last_ts) < 30.0
                    )

                    item = {
                        "id": turn.turn_id,
                        "kind": "assistant",
                        "ts": turn.ts_iso,
                        "agent_id": aid,
                        "agent_label": alabel,
                        "thinking": _truncate(full_thinking, 12000) if full_thinking else "",
                        "thinking_tokens_est": think_est,
                        "thinking_ms": int(round(turn.sum_think_ms)),
                        "text": _truncate(full_text, 16000) if full_text else "",
                        "tools": tools_clean,
                        "step_summary": step_summary,
                        "has_running_tool": has_running_tool,
                        "running_tool_label": running_tool_label,
                        "duration_s": dur_s,
                        "usage": {
                            "input_tokens": turn.input_tokens + turn.cache_creation_tokens,
                            "cache_read_tokens": turn.cache_read_tokens,
                            "output_tokens": turn.output_tokens,
                        },
                        "tps": turn_tps,
                        "stop_reason": turn.stop_reason,
                        "is_streaming": is_streaming,
                    }
                    merged.append((ts_epoch, order_idx, item))

        merged.sort(key=lambda x: (x[0], x[1]))
        total_items = len(merged)
        sliced = [x[2] for x in merged[-limit:]]
        return total_items, sliced

    def _find_session_desc(self, session_id: Optional[str]) -> Optional[Dict[str, Any]]:
        sessions = self._discover_sessions()
        if not sessions:
            return None
        if not session_id:
            return sessions[0]
        for s in sessions:
            if s["session_id"] == session_id:
                return s
        return None

    def get_active_snapshot(self, api_metrics: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Return compact claude_summary + active_agents for GET /api/state."""
        with self._lock:
            desc = self._find_session_desc(None)
            if desc is None:
                return {"claude_summary": {"available": False}, "active_agents": []}
            data = self._build_session_data(desc, api_metrics=api_metrics)
            return {
                "claude_summary": data["summary"],
                "active_agents": data["agents"][:25],
            }

    def list_sessions(self, api_metrics: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Return GET /api/claude/sessions payload (fast O(1) IO for historical sessions)."""
        with self._lock:
            descs = self._discover_sessions(force=False)
            if not descs:
                return {"ok": True, "available": False, "sessions": []}
            summaries: List[Dict[str, Any]] = []
            for idx, d in enumerate(descs):
                if idx == 0:
                    data = self._build_session_data(d, api_metrics=api_metrics)
                    summaries.append(data["summary"])
                else:
                    summaries.append(self._fast_session_summary(d))
            summaries.sort(key=lambda s: s.get("updated_at", 0.0), reverse=True)
            return {"ok": True, "available": True, "sessions": summaries[:25]}

    def get_agents(
        self,
        session_id: Optional[str] = None,
        api_metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Return GET /api/claude/agents payload."""
        with self._lock:
            desc = self._find_session_desc(session_id)
            if desc is None:
                return {
                    "ok": True,
                    "available": False,
                    "session_id": session_id or "",
                    "session": {"available": False},
                    "workflows": [],
                    "agents": [],
                }
            data = self._build_session_data(desc, api_metrics=api_metrics)
            return {
                "ok": True,
                "available": True,
                "session_id": desc["session_id"],
                "session": data["summary"],
                "workflows": data["workflows"],
                "agents": data["agents"],
            }

    def _read_cached_plan_text(self, path: Path) -> Optional[Tuple[str, float]]:
        key = str(path)
        try:
            st = path.stat()
            if not path.is_file() or st.st_size <= 0:
                return None
        except OSError:
            return None
        cached = self._plan_cache.get(key)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2], st.st_mtime
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                md = fh.read(_MAX_PLAN_CHARS)
        except OSError:
            return None
        self._plan_cache[key] = (st.st_mtime_ns, st.st_size, md)
        return md, st.st_mtime

    def _build_inspector_payload(self, session_data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        summary: Dict[str, Any] = session_data["summary"]
        agents: List[Dict[str, Any]] = session_data["agents"]
        workflows: List[Dict[str, Any]] = session_data["workflows"]
        raw_agents: List[Dict[str, Any]] = session_data["_raw_agents"]
        cwd = str(summary.get("cwd") or "")
        cwd_norm = _norm_path_key(cwd).rstrip("/") if cwd else ""

        # 1. Build Running / Completed tasks (subagents, workflows, active running shell commands)
        running_tasks: List[Dict[str, Any]] = []
        completed_tasks: List[Dict[str, Any]] = []
        agent_by_id = {a["id"]: a for a in agents}

        for a in agents[1:]:
            st = a["state"]
            is_run = st in ("generating", "thinking", "prefill", "tool_use")
            is_q = st == "queued"
            task_state = "running" if is_run else ("queued" if is_q else "completed")
            tok_total = int(a["context_tokens"] or 0) or (int(a["input_tokens"]) + int(a["output_tokens"]))
            live_tps_val = float(a["live_tps"] or 0.0)
            raw_status = str(a["status_text"] or "")
            clean_status = (
                (_TPS_SUFFIX_RE.sub("", raw_status).strip() or raw_status)
                if live_tps_val > 0
                else raw_status
            )
            item = {
                "id": a["id"],
                "label": a["label"],
                "short_label": a["short_label"],
                "role": a["role"],
                "badge": "Agent",
                "state": task_state,
                "status_text": clean_status,
                "elapsed_s": int(a["elapsed_s"] or 0),
                "tokens": tok_total,
                "tool_calls": int(a["tool_calls"] or 0),
                "live_tps": live_tps_val,
                "avg_tps": float(a["avg_tps"] or 0.0),
                "avatar_tone": a["avatar_tone"],
            }
            if is_run or is_q:
                running_tasks.append(item)
            else:
                completed_tasks.append(item)

        # Workflow summary tasks
        for wf in workflows:
            wf_agents = [agent_by_id[aid] for aid in wf["agent_ids"] if aid in agent_by_id]
            any_running = any(a["state"] in ("generating", "thinking", "prefill", "tool_use") for a in wf_agents)
            any_queued = any(a["state"] == "queued" for a in wf_agents)
            done_cnt = sum(1 for a in wf_agents if a["state"] in ("done", "idle"))
            wf_state = "running" if any_running else ("queued" if any_queued else "completed")
            live_tps = max((float(a["live_tps"] or 0.0) for a in wf_agents), default=0.0)
            avg_list = [float(a["avg_tps"]) for a in wf_agents if float(a["avg_tps"] or 0.0) > 0]
            wf_avg = round(sum(avg_list) / len(avg_list), 1) if avg_list else 0.0
            wf_tok = sum(int(a["context_tokens"] or 0) for a in wf_agents)
            wf_tools = sum(int(a["tool_calls"] or 0) for a in wf_agents)
            wf_elapsed = max((int(a["elapsed_s"] or 0) for a in wf_agents), default=0)
            wf_item = {
                "id": wf["id"],
                "label": wf["name"],
                "short_label": _truncate(wf["name"], 24),
                "role": "workflow",
                "badge": "Workflow",
                "state": wf_state,
                "status_text": f"{wf['phase']} ({done_cnt}/{len(wf_agents)} done)" if wf_agents else wf["phase"],
                "elapsed_s": wf_elapsed,
                "tokens": wf_tok,
                "tool_calls": wf_tools,
                "live_tps": live_tps,
                "avg_tps": wf_avg,
                "avatar_tone": _deterministic_avatar_tone(wf["id"], "workflow"),
            }
            if any_running or any_queued:
                running_tasks.append(wf_item)
            else:
                completed_tasks.append(wf_item)

        # Active running shell commands (Bash / PowerShell)
        for ra in raw_agents:
            st_obj: _AgentFileState = ra["state_obj"]
            for turn_id in reversed(st_obj.turn_order[-2:]):
                turn = st_obj.turns[turn_id]
                for t in turn.tools:
                    if t["category"] != "shell":
                        continue
                    tid = t["id"]
                    if tid in st_obj.resolved_tool_ids:
                        continue
                    t_ts = st_obj.tool_ts_by_id.get(tid, 0.0)
                    if t_ts > 0 and (now - t_ts) < 180.0:
                        running_tasks.append(
                            {
                                "id": f"cmd-{tid}",
                                "label": t["summary"] or t["target"] or "Shell command",
                                "short_label": _truncate(t["target"] or t["summary"] or "Command", 24),
                                "role": ra["role"],
                                "badge": "Command",
                                "state": "running",
                                "status_text": f"Running ({int(now - t_ts)}s)",
                                "elapsed_s": int(max(0.0, now - t_ts)),
                                "tokens": 0,
                                "tool_calls": 1,
                                "live_tps": 0.0,
                                "avg_tps": 0.0,
                                "avatar_tone": _deterministic_avatar_tone(ra["id"], ra["role"]),
                            }
                        )

        running_tasks.sort(key=lambda x: (0 if x["state"] == "running" else 1, -x["live_tps"]))

        # 2. Aggregate files_changed across all agents
        merged_files: Dict[str, Dict[str, Any]] = {}
        plan_cands: List[Tuple[int, float, str, str]] = []
        edited_dirs: Set[Path] = set()

        for ra in raw_agents:
            aid = ra["id"]
            alabel = ra["label"]
            st_obj = ra["state_obj"]
            plan_cands.extend(st_obj.plan_candidates)
            for fkey, ev in st_obj.file_events.items():
                if ev["action"] != "read":
                    try:
                        edited_dirs.add(Path(ev["path"]).parent)
                    except Exception:
                        pass
                cur = merged_files.get(fkey)
                if cur is None:
                    raw_p = ev["path"]
                    norm_p = raw_p.replace("\\", "/")
                    if cwd_norm and _norm_path_key(raw_p).startswith(cwd_norm + "/"):
                        rel_p = norm_p[len(cwd_norm) + 1 :]
                    else:
                        rel_p = _short_path(raw_p)
                    merged_files[fkey] = {
                        "path": raw_p,
                        "filename": ev["filename"],
                        "rel_path": rel_p or ev["filename"],
                        "action": ev["action"],
                        "added_lines": int(ev["added_lines"]),
                        "removed_lines": int(ev["removed_lines"]),
                        "edit_count": int(ev["edit_count"]),
                        "agent_id": aid,
                        "agent_label": alabel,
                        "updated_at": round(float(ev["updated_at"]), 1),
                        "diff_preview": ev["diff_preview"],
                    }
                else:
                    if ev["action"] == "created" or (ev["action"] == "edited" and cur["action"] == "read"):
                        cur["action"] = ev["action"]
                    cur["added_lines"] += int(ev["added_lines"])
                    cur["removed_lines"] += int(ev["removed_lines"])
                    cur["edit_count"] += int(ev["edit_count"])
                    if float(ev["updated_at"]) >= float(cur["updated_at"]):
                        cur["updated_at"] = round(float(ev["updated_at"]), 1)
                        cur["agent_id"] = aid
                        cur["agent_label"] = alabel
                        if ev["diff_preview"]:
                            cur["diff_preview"] = ev["diff_preview"]
                    elif not cur["diff_preview"] and ev["diff_preview"]:
                        cur["diff_preview"] = ev["diff_preview"]

        files_list = list(merged_files.values())
        files_list.sort(
            key=lambda f: (0 if f["action"] in ("created", "edited") else 1, -(f["updated_at"] or 0.0))
        )
        files_list = files_list[:80]

        # 3. Resolve best Plan Markdown (priority: .claude/plans or ExitPlanMode > session PLAN/ARCHITECTURE.md > cwd fallback)
        plan_out: Dict[str, Any] = {
            "available": False,
            "title": "",
            "source_path": "",
            "source_label": "",
            "updated_at": 0.0,
            "markdown": "",
        }
        plan_cands.sort(key=lambda c: (c[0], -c[1]))
        for _prio, ts_val, src_path, inline_md in plan_cands:
            if inline_md:
                plan_out = {
                    "available": True,
                    "title": _extract_markdown_title(inline_md, "Session Plan"),
                    "source_path": src_path,
                    "source_label": src_path,
                    "updated_at": round(ts_val, 1),
                    "markdown": inline_md[:_MAX_PLAN_CHARS],
                }
                break
            p_obj = Path(src_path)
            res = self._read_cached_plan_text(p_obj)
            if res is not None:
                md_text, mtime = res
                plan_out = {
                    "available": True,
                    "title": _extract_markdown_title(md_text, p_obj.stem),
                    "source_path": str(p_obj),
                    "source_label": _short_path(str(p_obj)) or p_obj.name,
                    "updated_at": round(mtime, 1),
                    "markdown": md_text,
                }
                break

        if not plan_out["available"] and cwd:
            search_roots: List[Path] = [Path(cwd)]
            # Include immediate project subdirectory where edits happened (e.g. cwd/my-app)
            for ed_dir in sorted(edited_dirs, key=lambda d: len(d.parts))[:4]:
                try:
                    rel_parts = ed_dir.relative_to(Path(cwd)).parts
                    if rel_parts:
                        cand_root = Path(cwd) / rel_parts[0]
                        if cand_root not in search_roots:
                            search_roots.append(cand_root)
                except ValueError:
                    continue
            for root in search_roots:
                for fname in ("PLAN.md", "ARCHITECTURE.md", "DESIGN.md"):
                    cand = root / fname
                    res = self._read_cached_plan_text(cand)
                    if res is not None:
                        md_text, mtime = res
                        plan_out = {
                            "available": True,
                            "title": _extract_markdown_title(md_text, cand.stem),
                            "source_path": str(cand),
                            "source_label": _short_path(str(cand)) or cand.name,
                            "updated_at": round(mtime, 1),
                            "markdown": md_text,
                        }
                        break
                if plan_out["available"]:
                    break

        return {
            "ok": True,
            "available": True,
            "session_id": summary["session_id"],
            "session": summary,
            "tasks": {
                "running": running_tasks,
                "completed": completed_tasks,
            },
            "files_changed": files_list,
            "plan": plan_out,
        }

    def get_inspector(
        self,
        session_id: Optional[str] = None,
        api_metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Return GET /api/claude/inspector payload (tasks, files_changed, plan)."""
        with self._lock:
            desc = self._find_session_desc(session_id)
            if desc is None:
                return {
                    "ok": True,
                    "available": False,
                    "session_id": session_id or "",
                    "session": {"available": False},
                    "tasks": {"running": [], "completed": []},
                    "files_changed": [],
                    "plan": {
                        "available": False,
                        "title": "",
                        "source_path": "",
                        "source_label": "",
                        "updated_at": 0.0,
                        "markdown": "",
                    },
                }
            data = self._build_session_data(desc, api_metrics=api_metrics)
            return self._build_inspector_payload(data)

    def get_session_chat(
        self,
        session_id: Optional[str] = None,
        agent: str = "all",
        limit: int = 120,
        api_metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Return GET /api/claude/session payload."""
        safe_limit = max(1, min(300, int(limit or 120)))
        safe_agent = (agent or "all").strip() or "all"
        with self._lock:
            desc = self._find_session_desc(session_id)
            if desc is None:
                return {
                    "ok": True,
                    "available": False,
                    "session": {"available": False},
                    "agents": [],
                    "workflows": [],
                    "total_items": 0,
                    "items": [],
                }
            data = self._build_session_data(desc, api_metrics=api_metrics)
            total_items, items = self._serialize_chat_items(
                data, agent_filter=safe_agent, limit=safe_limit
            )
            return {
                "ok": True,
                "available": True,
                "session": data["summary"],
                "agents": data["agents"],
                "workflows": data["workflows"],
                "total_items": total_items,
                "items": items,
            }
