# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 lollapalooza <https://github.com/aqua5230>

"""Preferences specific to the Windows tray."""

from __future__ import annotations

from typing import Literal

from usage_common.prefs import _load_preferences, _save_preferences

type TrayProvider = Literal["claude", "codex"]
# What the tray icon and taskbar label count: quota left (the default) or used.
type TrayValueMode = Literal["left", "used"]


def load_tray_provider() -> TrayProvider:
    # flakd fork: the Tray Display Source menu is gone, so the tray icon follows
    # the first Claude or Codex entry in GPTs to Display.
    preferences = _load_preferences()
    selected = preferences.get("quota_label_providers")
    if isinstance(selected, list):
        if "claude" in selected:
            return "claude"
        if "codex" in selected:
            return "codex"
    return "codex" if preferences.get("tray_provider") == "codex" else "claude"


def save_tray_provider(provider: object) -> bool:
    if not isinstance(provider, str) or provider not in ("claude", "codex"):
        return False
    preferences = _load_preferences()
    preferences["tray_provider"] = provider
    _save_preferences(preferences)
    return True


def load_tray_value_mode() -> TrayValueMode:
    return "used" if _load_preferences().get("tray_value_mode") == "used" else "left"


def save_tray_value_mode(mode: object) -> bool:
    if not isinstance(mode, str) or mode not in ("left", "used"):
        return False
    preferences = _load_preferences()
    preferences["tray_value_mode"] = mode
    _save_preferences(preferences)
    return True
