## 5.0.2+502 — stage B/C (brains, tools, offline engine, new UI)

### Added
- **Art Sentinel / Insight / Guardian** brains with real, sourced, per-account data.
- **Tool registry** (20 tools) with permission levels, validation, structured results
  and an audit trail; exposed over the bridge (`ai_tools`, `ai_tool_call`, `ai_brains`,
  `ai_scan_account`).
- **Idempotent send engine**: `send_ledger` claim per (account, kind, text, contact),
  `operations` table with a partial unique index, crash recovery that maps interrupted
  claims to `unknown` instead of retrying them.
- **Local engine** (`xart/local_engine`): trilingual NLU, knowledge-base retrieval,
  planner, verifying executor and 4-layer memory with credential redaction; GGUF model
  manager that reports absence honestly.
- **New start screen** (real state), **HyperIsland** live status centre, chat header with
  live Art states and real execution stages, in-chat account list.
- **Onboarding**: one continuous camera, a naturally hinged double door with light
  spill, and a pencil writing “Welcome to X.Art, [Name]. My name is Art.”.
- Bridge: `engine_status`, `engine_chat`; `ai_chat` returns localized steps + tool.

### Changed
- `main_not_sent` now requires a private chat and excludes `unknown`/`failed` contacts;
  new `main_failed_retry` audience for explicit retries.
- `intent` scoring prefers longer, more specific phrases (`گزارش کلی` beats `گزارش`).

### Fixed
- `JobState.skip` was incremented but never initialised.
- `active_limit` received a dict instead of an account string inside the tool layer.
- Guardian now explains a persisted official limit row even when the error text is gone.

### Verification
- 114 automated tests + bridge self-test green in CI run `52819919044`.

# Changelog — X.Art Shad 5.0.2+502 (Art rebuild)

## Defects fixed in this round

### 1. `Welcome to X.Art, %s.` on the onboarding board
* Root cause: string tables used printf `%s` while the formatter only resolved `{0}`.
* Fixed in all three languages; `A.f()` now resolves `{0}`, `{n}`, `{name}`, `%s`,
  `%n$s` and strips anything unresolved; `A.safeName()` supplies a localized fallback
  for empty names; the chat greeting was moved onto the same path.
* Guarded by `tests/test_localization.py` (fails on any printf placeholder).

### 2. Washed-out / white blurred screen
* Root cause A: light shell background showed through the console pages that draw
  white text and have no background of their own → white-on-white. Fixed with an
  opaque dark console surface in both themes.
* Root cause B: `BackdropFilter(sigma 18)` on every glass card → milky haze + GPU cost.
  Blur is now opt-in (default off, `sigma 10` when used).
* Root cause C: light glass was ~white on a white page, and the door transition flashed
  a full-frame white `ColoredBox`. Light glass is now opaque with a hairline border on a
  `#EDEFF4` page, and the flash became a bounded radial glow.
* Also removed `ClipRect` + `ShaderMask` from Art's portrait (could render him
  invisible) and added real fallbacks for a missing asset.

### 3. Settings entries
* Every row now performs a real, persisted action; AI Model Management added with
  honest live state (`ai_model_status`).

## Features added in this round
* Art chat: fixed character header with real states (idle / listening / thinking /
  working / speaking / happy / concerned) derived from the actual result, message
  entrance animation, stop-answer, per-message agent report details.
* App-control actions: Art can change theme, language, notifications, motion, reset
  appearance, open settings/accounts/intro, and stop a running job — all through
  `ArtActionService` (Dart) with audit and, for sensitive ones, confirmation.
* Account profile actions: `ai_account_update` is capability-checked against the real
  client and reports `applied: false` + reason when the library cannot edit — it never
  fakes success.
* AI Model Management page: real engine, real GGUF detection with byte size, real disk
  free/total, honest “no local LLM installed” state.
* Tests: 52 automated tests (was 38) + bridge self-test.

## Known limitations (unchanged, documented)
* No on-device run was possible in this environment; UI items remain
  “code-complete, not device-verified” in `docs/TEST_REPORT.md`.
* A neural on-device model (GGUF) is **not bundled**. See
  `docs/LOCAL_AI_STATUS.md`.
