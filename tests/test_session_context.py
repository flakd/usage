from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from loaders import session_context as sc

# Captured at import, before conftest's autouse fixture stubs it out per test.
_REAL_CANDIDATES = sc._candidates


def _claude_line(tokens: dict[str, int], model: str = "claude-opus-5-5", **extra: object) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "sessionId": extra.pop("sessionId", "s1"),
            "cwd": extra.pop("cwd", "C:\\dev\\usage"),
            "message": {"model": model, "usage": tokens},
            **extra,
        }
    )


@pytest.fixture
def homes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    claude = tmp_path / "claude"
    codex = tmp_path / "codex"
    monkeypatch.setattr(sc, "claude_config_dirs", lambda: [claude])
    monkeypatch.setattr(sc, "codex_home", lambda: codex)
    # Undo the conftest isolation for this module: it tests the scan itself.
    monkeypatch.setattr(sc, "_candidates", _REAL_CANDIDATES)
    sc._cache.clear()
    return claude, codex


def _write(path: Path, lines: list[str], age: float = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))


def test_claude_session_uses_last_main_thread_reply(homes: tuple[Path, Path]) -> None:
    claude, _ = homes
    _write(
        claude / "projects" / "C--dev-usage" / "s1.jsonl",
        [
            _claude_line({"input_tokens": 10, "cache_read_input_tokens": 1000}),
            _claude_line(
                {"input_tokens": 2, "cache_read_input_tokens": 90_000, "output_tokens": 8}
            ),
            _claude_line({"input_tokens": 5, "output_tokens": 5}, isSidechain=True),
        ],
    )
    [session] = sc.active_sessions()
    assert (session.service, session.project, session.tokens) == ("claude", "usage", 90_010)
    assert session.window == 200_000
    assert round(session.percent, 1) == 45.0


def test_claude_window_prefers_hook_then_model_then_size() -> None:
    assert sc.claude_window("claude-opus-5-5", 10, 500_000) == 500_000
    assert sc.claude_window("claude-opus-5-5[1m]", 10, None) == 1_000_000
    assert sc.claude_window("claude-opus-5-5", 300_000, None) == 1_000_000
    assert sc.claude_window("claude-opus-5-5", 10, None) == 200_000


def test_codex_session_reads_token_count_and_window(homes: tuple[Path, Path]) -> None:
    _, codex = homes
    _write(
        codex / "sessions" / "2026" / "11" / "29" / "rollout-x.jsonl",
        [
            json.dumps({"type": "session_meta", "payload": {"id": "c1", "cwd": "/w/api"}}),
            json.dumps(
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "last_token_usage": {"input_tokens": 100_000, "output_tokens": 2_000},
                            "model_context_window": 272_000,
                        },
                    },
                }
            ),
        ],
    )
    [session] = sc.active_sessions()
    assert (session.service, session.session_id, session.project) == ("codex", "c1", "api")
    assert session.tokens == 102_000 and session.window == 272_000


def test_idle_sessions_are_skipped_and_newest_comes_first(homes: tuple[Path, Path]) -> None:
    claude, _ = homes
    base = claude / "projects" / "p"
    _write(base / "old.jsonl", [_claude_line({"input_tokens": 1}, sessionId="old")], age=5 * 3600)
    _write(base / "a.jsonl", [_claude_line({"input_tokens": 1}, sessionId="a")], age=60)
    _write(base / "b.jsonl", [_claude_line({"input_tokens": 1}, sessionId="b")], age=0)
    assert [s.session_id for s in sc.active_sessions()] == ["b", "a"]


def test_hook_window_overrides_the_guess(homes: tuple[Path, Path]) -> None:
    claude, _ = homes
    _write(claude / "projects" / "p" / "s1.jsonl", [_claude_line({"input_tokens": 50_000})])
    [session] = sc.active_sessions(hook_windows={"s1": 1_000_000})
    assert session.window == 1_000_000


def test_garbage_lines_are_ignored(homes: tuple[Path, Path]) -> None:
    claude, _ = homes
    _write(claude / "projects" / "p" / "s1.jsonl", ["{not json", '"assistant" "usage"', ""])
    assert sc.active_sessions() == []
