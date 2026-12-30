# X.Art Shad 5.0.2+502 — Architecture of the Art rebuild

> Every capability below is implemented in the shipped code path. Nothing is a
> mock page: each screen calls the Python core through the `xart/bridge`
> MethodChannel, and the Python core is the only place that touches the database.

## 1. Layers

```
lib/                         Flutter UI (presentation only)
  main.dart                  entry: splash → Art onboarding (first run) → shell
  shell/                     shell, dock, HyperIsland status center
  design_system/ds.dart      single design system (tokens, glass, bubbles, motion)
  localization/art_strings.dart  English / فارسی / العربية strings for all new surfaces
  onboarding/art_onboarding.dart  cinematic 7-stage scene + short later entry
  ai/art_client.dart         typed client for the orchestrator (offline)
  ai/art_actions.dart        controlled service layer: Art may only change the app here
  ai/ai_chat_page.dart       AI tab: fixed Art header with real states, chat, agent
                             reports, action confirmations, stop-answer
  settings/art_settings_page.dart  rebuilt Settings (Light/Dark, 3 languages, AI, audit, limits)
  pages/*.dart               existing feature pages (accounts, contacts, messaging, reports)

python/xart/                 Core (all business logic, offline)
  bridge.py                  single entry point: call(method, args_json) → JSON
  db.py                      SQLite WAL engine: dedup, state machine, filters, audit, limits
  ai.py                      Art orchestrator + Campaign/Account agents + intent + memory
  limits.py                  Shad limits engine (official limits only, no bypass)
                             ai_account_update / ai_model_status live in bridge.py
  store.py / util.py         settings, texts, sessions, helpers
tests/                       Python test suite executed in CI
```

Dependency rule: UI → bridge → (db, ai, limits, store). No module reads the
SQLite file directly except `db.py`; agents never execute sensitive work
themselves — they return reports and plans to Art.

## 2. Three-agent architecture

| Agent | Source file | Responsibility |
|---|---|---|
| **Art — Mother AI / orchestrator** | `ai.py::Art` | language + intent, account resolution, routing, synthesis, confirmation gate, memory, error explanation |
| Assistant 01 — Campaign Intelligence | `ai.py::CampaignAgent` | contacts, main/verify stats, duplicate detection, error history, eligible counts |
| Assistant 02 — Account & System Intelligence | `ai.py::AccountAgent` | account registry, session/limit health, error log, DB health |

Every agent report carries the required contract:

```json
{ "request_id": "art-1a2b3c4d", "source_agent": "campaign_agent",
  "task": "main_stats", "result": {...}, "confidence": 0.9,
  "timestamp": 1766000000, "warnings": [], "requires_confirmation": false }
```

Art never presents an uncertain report as fact: the reply is generated from the
report data, and `unknown` delivery states are surfaced as `unknown`.

### Confirmation gate
`Art.chat()` may produce a plan (account, message type, eligible / already sent /
other accounts / unknown / elapsed). The plan is stored under a one-time token and
returned with `requires_confirmation: true`. Execution happens only in
`Art.confirm(token)`; a token is popped on first use, so a double tap cannot
execute twice.

## 3. Offline intelligence

* **Local intent engine** — trilingual keyword/normalization parser (`parse_intent`).
* **Local data analysis** — SQLite aggregation (`get_dashboard_counts`, `batch_classify_*`).
* **Local command parser** — intent → plan → controlled executor.
* **Local conversation memory** — short-term context (topic, account, pending op)
  in memory; long-term preferences persisted in `art_memory.json` with a key
  whitelist (`display_name`, `preferred_lang`, `theme`, …).
* **Local agent coordinator** — `Art` composes both agents in one request.
* **Optional online provider** — a Settings switch, **off by default and unused**;
  the UI states that all current features run locally. No secret is ever sent
  anywhere; no claim of “fully offline” is made for anything that would need an API.

Secrets are rejected by construction: `_SECRET_KEYS` and the memory whitelist make
`ai_memory_set(key="password")` fail, and `audit_add` rejects `password`, `otp`,
`code=`, `2fa`, `token` in the action name.

## 4. Send path guarantees

`bridge._run_send()` is the only sender. Order of operations per message:

1. **Cross-account duplicate gate** — `batch_classify_cross_account()` for the exact
   normalized content hash. `sent_by_current`, `sent_by_other` or `unknown` ⇒ skip.
2. **Official-limit gate** — `limits.capacity()`; a blocked account cannot start a job
   at all (`m_job_start` refuses with a trilingual explanation).
3. Send via the official client, then `record_send_result()` (`sent` / `failed` / `unknown`).
4. On failure: `limits.record_error()` classifies restriction / auth / network,
   stores an official wait **only when the service stated one**, and writes an audit row.

Two-stage campaign is enforced by data, not by UI: verify states require a prior
`MAIN_SENT` for the same contact, and the verify path skips anyone whose verify text
is already recorded (`missing_main`, `already`).

Four DB-backed audience filters (`ShadDB.audience_filter`):

| UI mode | DB rule |
|---|---|
| `main_not_sent` | no successful `main` row for this main text |
| `no_pv` | contact has no phone (no private-chat number) |
| `main_sent_no_verify` | successful `main` row, no `verify` row |
| `verify_not_sent` | no successful `verify` row for this verify text |

`order` (`newest` / `oldest` / `no_chat` / `random`) is also applied in the core, so
the chips are functional, not decorative.

## 4b. Art → app control (service layer)

The orchestrator never edits state. It returns a validated action object:

```json
{"type": "set_theme", "value": "dark"}      // settings
{"type": "set_account_name", "value": "acc1", "use_default": true}  // sensitive
```

* Non-destructive settings actions are applied immediately by `ArtActionService`
  (Dart) through `AppState`, then audited.
* Sensitive actions (account profile, reset appearance) return
  `requires_confirmation: true` with a one-time token; `Art.confirm()` returns
  `{kind: "action", requires_client_execution: true}` and **no** state is reported as
  applied. The Dart layer applies it and reports the real result.
* Account profile edits go to `ai_account_update`, which probes the real client for a
  profile-editing capability and returns `applied: false` + `reason`
  (`unsupported_by_client`, `no_session`, `no_value`, `too_long`) instead of faking it.

## 4c. Layer/contrast rules (enforced after the white-haze defect)

* `GlassCard` blurs only on request (`blur: false` by default) — no full-surface
  `BackdropFilter` stacks.
* Light mode glass is opaque with a hairline border; the page is `#EDEFF4`, so text
  contrast never depends on what is behind a card.
* Console pages are wrapped in an opaque dark surface in both themes.
* No full-frame white overlay exists anywhere; the door transition uses a bounded
  radial glow.
* Every image/avatar has an `errorBuilder`; no blank or white stage is possible.

## 5. Limits engine (no bypass)

* Detects restriction signatures in en/fa/ar, parses waits (`s`, `min`, `h`, `ثانیه`,
  `دقیقه`, `ساعت`, `ثانية`, …).
* Separates **network** and **auth** errors from restrictions.
* Duration unknown ⇒ recorded as UNKNOWN (never invented) and reported as such.
* Capacity of a blocked account is **0**; the engine has no code path that spreads a
  campaign over other accounts to avoid a limit.
* `audit_log` records `job_started`, `job_blocked_limit`, `error_*`, `audience_filter`,
  `campaign_confirmed`, `limits_cleared`, `language_changed`, `local_data_cleared`.

## 6. Design system

Single source `DS` (deep black `#000000`, charcoal `#16161A`, soft white `#F7F7FA`),
glass surfaces, bubble dialogs (`showArtSheet`), Art portrait avatar (one character,
one asset), typed motion (easeOutCubic, 180–620 ms).

Dock: Home · Accounts · Contacts · Messages · **AI** (Art's avatar as the tab icon).
HyperIsland stays the status center; Settings moved to the header control and the AI
menu. Settings is rebuilt from scratch: **Light / Dark only**, **English / فارسی /
العربية** (default English), AI settings, memory, limits, audit, data clearing,
replay of the cinematic intro, terms, support, about.

### Documented limitation
Dense console pages (Accounts / Contacts / Messaging / Reports) keep a fixed dark
console surface in both themes because their logs and tables are designed for dark
contrast; every rebuilt surface (shell chrome, home, AI, settings, onboarding,
dialogs, HyperIsland) follows the selected Light/Dark theme. This is intentional and
visually coherent, and is called out here rather than hidden.

## 7. Security

* Sessions remain in the existing Keystore-protected store; Art never receives them.
* OTP / 2FA / passwords are never written to memory, chat history, audit log or Logcat.
* Sensitive operations pass through `Art.confirm()` and the limits gate.
* Local data can be cleared from Settings; audit log is readable and append-only from the UI.

## 4d. Brains, tools and the idempotent send engine (v5.0.2 stage B/C)

**Three brains** (`python/xart/brains/`), all offline, all read/write local DB only:

| Brain | File | Contract |
|---|---|---|
| Art Sentinel | `sentinel.py` | `scan()` classifies every contact exactly once (MAIN_SENT / MAIN_NOT_SENT / MAIN_FAILED / NO_PRIVATE_CHAT / MAIN_STATUS_UNKNOWN / CONFIRMATION_*). Unknown is never counted as "not sent". Empty account ⇒ `complete:false, reason:no_local_contacts` instead of zeros. |
| Art Insight | `insight.py` | Per-account and all-account analytics from `ShadDB`; a value that cannot be proven is `None`, never `0`; detects accounts that need re-login. |
| Art Guardian | `guardian.py` | Versioned knowledge base (`python/xart/knowledge/shad_kb.json`, 7 sourced entries) + error classification with certainty `confirmed / documented / uncertain`; refuses to invent a send ceiling. |

**Tool registry** (`python/xart/tools.py`): 20 tools, each with a permission
(`read` / `write` / `sensitive`), input validation, structured `{"ok":…,"data":…}`
results, `ToolError` codes and an audit row per call. `sensitive` tools return a
**plan** (`requires_confirmation: true`) and never mutate platform state themselves.
Exposed to Flutter through `ai_tools`, `ai_tool_call`, `ai_brains`, `ai_scan_account`.

**Duplicate prevention** — three independent layers:

1. `audience_filter` semantics: `main_not_sent` requires a private chat and excludes
   unknown/failed; `main_failed_retry` is the only explicit retry audience;
   `main_sent_no_verify` gates stage 2 (verify may never start on its own).
2. `send_ledger` — PRIMARY KEY `(account, kind, content_hash, guid)`. `reserve_send()`
   is one atomic insert: worker A wins, worker B (or a retried callback) is rejected by
   SQLite, not by a Python `if`. `finalize_send()` records `sent/failed/unknown`;
   `unknown` is terminal and is never retried automatically.
3. `operations` — one row per started operation plus a **partial unique index** on
   `campaign_key` for `state IN (starting,running,stopping)`, so two queues cannot run
   the same campaign; `recover_stale_operations()` turns crashed claims into `unknown`
   and stale operations into `failed`.

**Local engine** (`python/xart/local_engine/`): `nlu` (trilingual intent+slots, Persian
and Arabic digits) → `retrieval` (idf-scored knowledge base) → `planner` (intent→tool,
localized steps) → `executor` (calls the registered tool, verifies the result shape,
reports `verified`/`verify_failed`) → `memory` (short/long/operational/knowledge, with
credential redaction). `llm.py` is the model manager: real file scan, SHA-256,
RAM budget, install/verify/remove, load/unload/benchmark and the JNI contract;
`llm.present=false` / `llm.active=false` are reported truthfully whenever the model
is missing or unloaded, and the deterministic engine answers.

**UI wiring**: `HomePage` (real-state start surface) + `HyperIsland` (live status
centre: engine, accounts, running op, last error) + chat header with a live mood label
and the engine's real execution stages; onboarding uses one continuous camera and a
hinged door (two leaves rotating on perspective hinges) plus a pencil that writes the
greeting.

## 4e. The neural layer (v5.0.2 stage D)

```
Flutter chat ─► bridge.chat ─► Art.chat
                                  │  NLU (parse_intent)  ← fast, deterministic, always first
                                  ├─ confident & known intent → deterministic answer (no model)
                                  └─ otherwise → MotherBrain.handle
                                                   │  plan:   ChatML + tool catalogue + working memory
                                                   │          → strict JSON {tool, args, say}
                                                   │  validate (registry, permission, account guard)
                                                   │  tool call (real DB read/write, audited)
                                                   │  grounded answer + second call to phrase it
                                                   └─ model absent/timeout/bad JSON → NLU path answers
```

* **Runtime**: llama.cpp built from source for `arm64-v8a` (`android_overlay/cpp`),
  `LlamaBridge.kt` → `xart_llama.cpp` (`nativeLoad/Generate/Info/Free`), GGUF shipped in
  `assets/models` and copied once into `files/xart_data/models` by `ModelProvisioner.kt`.
* **Model**: Qwen2.5-0.5B-Instruct Q4_K_M (ChatML), 491,400,032 B. 1.5B is installable
  from device storage through `llm_install`; the manager refuses unvalidated files.
* **Planner**: `python/xart/llm_brain.py`. The model never touches the DB or network; it
  emits a tool name + JSON args. Unknown tools are rejected (`rejected_tool`), account ids
  that do not exist are corrected to the active account or refused (`rejected_account`),
  `sensitive` tools return a plan for explicit confirmation, and a model reply that echoes
  JSON is replaced by the deterministic grounded sentence.
* **Context**: `ArtMemory` keeps the session transcript, the ordered ids of the last list
  and the last tool+account; that block is injected into the system prompt, which is what
  makes «دومی رو باز کن» / «همون قبلی» resolvable without phrase matching.
* **Honesty**: `llm_status` reports `present`, `active`, `reason`
  (`no_model_file` / `runtime_unavailable` / `ready`), file bytes, SHA-256, context size,
  `load_ms`, RSS and benchmark numbers — or nothing at all when the model is not loaded.
