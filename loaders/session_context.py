"""Context-window fill for every active Claude Code and Codex session.

Read-only. Claude Code writes one transcript per session under
``<config dir>/projects/<project>/<session>.jsonl``, whether the session runs
in a terminal, an IDE or the desktop app's Code tab; each assistant reply
records the prompt's token usage. Codex writes ``sessions/**/rollout-*.jsonl``
with ``token_count`` events that carry ``model_context_window``. Only the tail
of each file is read, and results are cached by (mtime, size).
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from loaders.claude_paths import claude_config_dirs
from loaders.codex_paths import codex_home

ACTIVE_SECONDS = 4 * 60 * 60
TAIL_BYTES = 512 * 1024
CLAUDE_DEFAULT_WINDOW = 200_000
CLAUDE_LONG_WINDOW = 1_000_000


@dataclass(frozen=True, slots=True)
class SessionContext:
    service: str  # "claude" or "codex"
    session_id: str
    project: str
    tokens: int
    window: int
    updated_at: float

    @property
    def percent(self) -> float:
        return max(0.0, min(100.0, self.tokens / self.window * 100)) if self.window else 0.0


_cache: dict[Path, tuple[float, int, SessionContext | None]] = {}


def _tail_lines(path: Path) -> list[str]:
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[1:] if size > TAIL_BYTES else lines  # first line may be cut


def _head_line(path: Path) -> str:
    with path.open("rb") as f:
        return f.readline(64 * 1024).decode("utf-8", errors="replace")


def _project_name(cwd: object, fallback: str) -> str:
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd.replace("\\", "/")).name or cwd
    return fallback


def claude_window(model: str, tokens: int, hook_window: int | None) -> int:
    """The session's window: the hook's exact size when known, else from the model id."""
    if hook_window:
        return hook_window
    if "[1m]" in model.lower() or tokens > CLAUDE_DEFAULT_WINDOW:
        return CLAUDE_LONG_WINDOW
    return CLAUDE_DEFAULT_WINDOW


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _read_claude(path: Path, mtime: float, hook_windows: dict[str, int]) -> SessionContext | None:
    for line in reversed(_tail_lines(path)):
        if '"assistant"' not in line or '"usage"' not in line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        message = entry.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        if not isinstance(usage, dict):
            continue
        tokens = (
            _int(usage.get("input_tokens"))
            + _int(usage.get("cache_read_input_tokens"))
            + _int(usage.get("cache_creation_input_tokens"))
            + _int(usage.get("output_tokens"))
        )
        if tokens == 0:
            continue
        session_id = str(entry.get("sessionId") or path.stem)
        model = str(message.get("model") or "") if isinstance(message, dict) else ""
        return SessionContext(
            service="claude",
            session_id=session_id,
            project=_project_name(entry.get("cwd"), path.parent.name),
            tokens=tokens,
            window=claude_window(model, tokens, hook_windows.get(session_id)),
            updated_at=mtime,
        )
    return None


def _read_codex(path: Path, mtime: float) -> SessionContext | None:
    head: dict[str, object] = {}
    try:
        meta = json.loads(_head_line(path))
        if isinstance(meta, dict) and meta.get("type") == "session_meta":
            payload = meta.get("payload")
            head = payload if isinstance(payload, dict) else {}
    except json.JSONDecodeError:
        pass
    for line in reversed(_tail_lines(path)):
        if '"token_count"' not in line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = entry.get("payload") if isinstance(entry, dict) else None
        info = payload.get("info") if isinstance(payload, dict) else None
        if not isinstance(info, dict):
            continue
        last = info.get("last_token_usage")
        window = _int(info.get("model_context_window"))
        if not isinstance(last, dict) or not window:
            continue
        tokens = _int(last.get("input_tokens")) + _int(last.get("output_tokens"))
        return SessionContext(
            service="codex",
            session_id=str(head.get("id") or path.stem),
            project=_project_name(head.get("cwd"), path.stem),
            tokens=tokens,
            window=window,
            updated_at=mtime,
        )
    return None


def _candidates(now: float) -> list[tuple[str, Path, float, int]]:
    found: list[tuple[str, Path, float, int]] = []
    patterns: list[tuple[str, Path, str]] = [
        ("claude", directory / "projects", "*/*.jsonl") for directory in claude_config_dirs()
    ]
    patterns.append(("codex", codex_home() / "sessions", "*/*/*/rollout-*.jsonl"))
    for service, root, pattern in patterns:
        try:
            paths = list(root.glob(pattern))
        except OSError:
            continue
        for path in paths:
            try:
                stat = path.stat()
            except OSError:
                continue
            if now - stat.st_mtime <= ACTIVE_SECONDS:
                found.append((service, path, stat.st_mtime, stat.st_size))
    return found


def active_sessions(
    now: float | None = None, hook_windows: dict[str, int] | None = None
) -> list[SessionContext]:
    """Sessions used in the last four hours, most recently used first."""
    now = time.time() if now is None else now
    windows = hook_windows or {}
    sessions: list[SessionContext] = []
    seen: set[Path] = set()
    for service, path, mtime, size in _candidates(now):
        seen.add(path)
        cached = _cache.get(path)
        if cached is not None and cached[0] == mtime and cached[1] == size:
            result = cached[2]
        else:
            try:
                result = (
                    _read_claude(path, mtime, windows)
                    if service == "claude"
                    else _read_codex(path, mtime)
                )
            except OSError:
                result = None
            _cache[path] = (mtime, size, result)
        if result is not None:
            if service == "claude" and result.session_id in windows:
                result = SessionContext(
                    result.service,
                    result.session_id,
                    result.project,
                    result.tokens,
                    windows[result.session_id],
                    result.updated_at,
                )
            sessions.append(result)
    for stale in set(_cache) - seen:
        del _cache[stale]
    sessions.sort(key=lambda s: s.updated_at, reverse=True)
    return sessions
