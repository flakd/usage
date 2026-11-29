# Plan: chat-app usage and context in the tray (flakd fork)

Status: **proposal**, not built. Goal: add ChatGPT Chat, ChatGPT Work, Claude Chat, Claude Cowork and Gemini to **GPTs to Display**, with each one's usage limit and the open chat's context fill.

## What the research found

| Surface | Usage limit available? | Per-chat context available? |
|---|---|---|
| Claude Chat (claude.ai), Claude Desktop, Claude Cowork | **Yes, and it is the same limit as Claude Code.** One plan, one 5-hour and one weekly window. claude.ai reads it from `claude.ai/api/organizations/{org}/usage` (`five_hour`, `seven_day`, `seven_day_opus`, `seven_day_sonnet`), which is undocumented. usage already shows these windows, and already reads Claude Desktop's local cache without credentials. | Only from the page: count the conversation's tokens. |
| ChatGPT Chat / ChatGPT Work (chatgpt.com) | **No limit endpoint.** Extensions count sent messages by watching `backend-api/conversation` POSTs and compare them with published caps. Codex has its own limits, which usage already shows. | Only from the page, estimated. |
| Gemini app (gemini.google.com) | Google publishes daily prompt caps per tier and is adding an in-app "% used" meter. No public API; one unofficial Go library scrapes it with browser cookies. | Only from the page, estimated. |

Chrome extensions that already do the context part (Tokeny, AI Limit Checker, Token Track, the open-source "AI Chat Context Window") all work the same way: a content script reads the open chat, counts tokens, and compares them with the model's window. None of them talk to a tray app. I could not find an extension named exactly "AI Toolbox"; it is probably one of these.

## Design: a companion browser extension

The tray app should **not** read browser cookie databases or session tokens. That is credential access, which upstream explicitly forbids, and it would break whenever Chrome changes its encryption. Instead:

1. **`usage-web` extension** (Chrome/Edge, Manifest V3, open source in this fork). Content scripts on `claude.ai`, `chatgpt.com`, `gemini.google.com`:
   - **Claude:** a same-origin `fetch` of the usage endpoint using the page's own session. No cookie leaves the browser. Context: the token count of the open conversation from the page's conversation JSON.
   - **ChatGPT:** counts sent messages per model in a rolling window against configurable caps. Context: a token estimate of the visible conversation compared with the model's window.
   - **Gemini:** reads the in-app usage meter when it exists, otherwise a prompt count against the tier's daily cap. Context: a token estimate.
   - "Work"/"Cowork" variants are told apart by workspace/org ID, so each shows as its own entry.
2. **Native-messaging host:** a tiny stdlib Python script registered for the extension only. It writes `~/.usage/web-status.json` atomically. That is the only bridge; there are no open ports.
3. **Tray:** a new loader reads `web-status.json` and adds the entries to **GPTs to Display** and the panel. Each value is labeled *estimated* where it is one.

## Honest limits
- ChatGPT and Gemini numbers are **estimates**; neither company publishes remaining quota.
- Undocumented endpoints can change without notice; each source fails soft to "--".
- Values update only while a tab for that service is open (or was open recently).

## Build order
1. Native host + `web-status.json` loader + tray entries (tested with fixture files).
2. Extension: Claude (most accurate) → ChatGPT → Gemini.
3. Load unpacked in Chrome; publish to the Chrome Web Store only if wanted.
