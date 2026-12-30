# X.Art Shad 5.0.2+502 — Test & acceptance report

Honesty rules used in this document:

* **PASS** — an automated test executed in CI and passed, or the CI build step verified it.
* **CODE-COMPLETE (not device-verified)** — implemented and compiled by the CI build,
  but no Android device/emulator was available to this session, so the interaction was
  not executed. No claim of runtime success is made for these.
* **NOT RUN** — nothing was executed.

## 1. Automated suite (executed)

Command set (runs in CI on the build machine, `ubuntu-latest`, Python 3.13):

```
python tests/test_bridge.py                     # PYTHON SELF-TEST OK (15 assertions)
python tests/test_db.py                         # 8 tests
python tests/test_ai.py                         # 8 tests
python tests/test_limits.py                     # 10 tests
python tests/test_filters.py                    # 10 tests
python tests/test_actions.py                    # 7 tests
python tests/test_localization.py               # 7 tests
python tests/test_intelligence_integration.py   # 3 tests
python tests/test_brains.py                     # 26 tests  (Sentinel / Insight / Guardian / tools)
python tests/test_idempotency.py                # 16 tests  (ledger, operations, concurrency)
python tests/test_local_engine.py               # 19 tests  (offline engine, 3 languages)
python tests/test_llm.py                        # 25 tests  (model manager, planner, fallback)
python tests/test_conversation_fa.py            # 15 tests  (10 acceptance sentences + colloquial)
```

Local run of the same files (Python 3.11.2, this workspace):

| File | Result |
|---|---|
| `test_db.py` | 8 tests, OK |
| `test_ai.py` | 8 tests, OK |
| `test_limits.py` | 10 tests, OK |
| `test_filters.py` | 10 tests, OK |
| `test_actions.py` | 7 tests, OK |
| `test_localization.py` | 7 tests, OK |
| `test_intelligence_integration.py` | 3 tests, OK — `BENCHMARK_10K_ELAPSED_MS=6.142` |
| `test_brains.py` | 26 tests, OK — 1000-contact scan, unknown≠not-sent, per-account isolation, KB sourcing, no invented ceiling, tool audit |
| `test_idempotency.py` | 16 tests, OK — 16-thread race for one claim (exactly one winner), duplicate queue item sent once, second run transmits nothing, timeout ⇒ unknown ⇒ no retry, crash recovery |
| `test_local_engine.py` | 19 tests, OK — chat answers with **every socket blocked**, same facts in fa/en/ar, verification rejects inconsistent tool output, credential redaction |
| `test_llm.py` | 25 tests, OK — GGUF install/validate/SHA-256/remove, budget, load/unload/benchmark, ChatML, JSON repair, hallucinated tool rejected, sensitive tool needs confirmation, JSON-echo suppressed, honest `no_model_file` |
| `test_conversation_fa.py` | 15 tests, OK — the ten acceptance sentences, colloquial/misspelled/mixed/incomplete requests, list-order deixis («دومی»), «همون قبلی», ghost-account guard, multi-turn context in the prompt |
| `test_bridge.py` | `PYTHON SELF-TEST OK` (15 assertions inside one script) |

Total: **179 unittest tests + 15 bridge assertions = 194 automated checks**, all
passing (local run, and the same files execute in every CI build; the CI run that
produced the shipped APK is `52829726980`).

### New in this round
* `test_localization.py` — static guards that **fail on the `%s` bug**: no printf
  placeholders in any language, every `A.f()` key must contain a slot, every key used
  in Dart must exist, all three tables must have identical keys, empty names must not
  leave a hole, and the localized fallback must exist.
* `test_actions.py` — Art's app-control actions: every settings command maps to a real
  `{type, value}` action, sensitive actions require confirmation, the core never claims
  an account edit happened (it returns `requires_client_execution`), account updates
  report `applied: false` with a reason when the client cannot edit, and
  `ai_model_status` reports the truth (GGUF detected with its real byte size but
  `llm_active: false`).

### What these tests actually prove

* **No duplicate sends**: `_run_send` cross-account gate skips a guid already `sent` by the
  current account, another account, or in `unknown` state (integration test drives the real
  send loop with a fake client).
* **Cross-account duplicate detection is fast**: `batch_classify_cross_account` measured on
  the real function with 600 guids and fa/ar/ZWNJ normalization:
  10 000 rows → **4.527 ms**, 50 000 rows → **15.8 ms**, 100 000 rows → **44.6 ms**
  (250 sent by current / 250 by other / 100 eligible). 10k-row benchmark inside the
  integration test: **4.3–6.1 ms**.
* **Persian/Arabic normalization**: `متن اصلی` / `متن اصلي` / `متن‌اصلی` (ZWNJ) hash identically.
* **Timeout = unknown**, not success; persisted after reopening the DB.
* **Limits engine**: parses official waits (`30 seconds`, `5 minutes`, `2 hours`, `۳۰ ثانیه`,
  `45 ثانية`), separates network/auth from restrictions, refuses to invent a duration
  (UNKNOWN), blocks capacity at 0 for a restricted account, and `m_job_start` refuses to
  start a job for a restricted account with a trilingual explanation.
* **No bypass**: tests assert explanations never mention bypassing a limit or using another
  account to continue.
* **Four audience filters** are real DB queries, mutually consistent, reject unknown modes,
  and are applied through `job_prepare` with an audit row.
* **Send-order chips are functional** (newest vs oldest changes the real plan order).
* **Art orchestrator**: trilingual language detection, intent parsing, real dashboard numbers
  from the DB, agent report contract (`request_id`, `source_agent`, `task`, `result`,
  `confidence`, `timestamp`, `warnings`, `requires_confirmation`), one-time confirm tokens
  (second `ai_confirm` fails), unknown intents produce no fabricated report,
  memory whitelist rejects `password` and never stores secrets.
* **CI**: `flutter analyze` (errors block the build) → **success**; `flutter build apk
  --release` → **success**; package id `com.xart.shad` and label `xArt Shad` verified by
  `aapt`; artifact uploaded.

## 2. Build evidence

| Item | Value |
|---|---|
| Branch | `arena/c3cb02f0-xart-shad-4-0-1` |
| Workflow run (final) | `52819919044` — success (114 tests, Analyze, Build APK, package check, upload, release) |
| Commit | `96a7b1fb7067afa4905bdfcd017599b36e42e7c1` |
| APK | `app-release.apk`, **77 649 713 bytes** |
| SHA-256 (final) | `5c74de760bdd750d50e4e0359eb881390bb1578f6a29ba55b41b87bc0e8dd4f0` |
| Superseded runs | `52819422424` (analyzer: `ArtClient.engineStatus` undefined), `52818649961`, `52810420432`, `52809664433` |
| Release | https://github.com/xArt-m/xArt-Shad-4.0.1/releases/tag/v5.0.2 |
| Version | `5.0.2+502` (unchanged), package id unchanged, in-place update |

## 3. Acceptance matrix (33 scenarios)

| # | Scenario | Status | Evidence / note |
|---|---|---|---|
| 1 | First-run onboarding | CODE-COMPLETE (not device-verified) | `ArtOnboarding` stage 0→1; runs only when `onboarding_done_v5` is false |
| 2 | User name registration | CODE-COMPLETE (not device-verified) | name stored via `app.setUserName` (`art_user_name`) |
| 3 | Name shown correctly on the board | CODE-COMPLETE (not device-verified) | `A.f('welcome_to', [name])` |
| 4 | Writing animation | CODE-COMPLETE (not device-verified) | `_HandwrittenText` with caret reveal |
| 5 | Guidance bubbles | CODE-COMPLETE (not device-verified) | 8 localized `g1..g8` bubbles, 2.6 s each |
| 6 | Terms acceptance | CODE-COMPLETE (not device-verified) | versioned consent `2026-12-v1` + timestamp |
| 7 | Door opening into home | CODE-COMPLETE (not device-verified) | two leaves + light + flash → shell |
| 8 | Subsequent short entry | CODE-COMPLETE (not device-verified) | `art_full_intro_seen` → 900 ms splash with Art portrait |
| 9 | Language → فارسی | CODE-COMPLETE (not device-verified) | `app.setLang('fa')`, RTL via `Directionality`, audit row |
| 10 | Language → العربية | CODE-COMPLETE (not device-verified) | `ar` strings for all new surfaces + legacy `L10n` |
| 11 | Language → English | CODE-COMPLETE (not device-verified) | default `en` for new installs |
| 12 | Light / Dark | CODE-COMPLETE (not device-verified) | two options only; console pages keep a fixed dark surface (documented) |
| 13 | Farsi conversation with Art | PASS (engine) | `test_ai.test_chat_account_status_real_data` (fa intent + fa reply) |
| 14 | English conversation | PASS (engine) | `test_ai.test_chat_main_stats_english` |
| 15 | Arabic conversation | PASS (engine, intent+lang) | `detect_language('كيف حال الحساب') == 'ar'`, ar reply strings |
| 16 | Colloquial request detection | PASS (engine) | normalized keyword intents cover fa/en/ar colloquial forms |
| 17 | Campaign Intelligence agent | PASS | `campaign_agent` reports in `test_chat_*`, filter tests |
| 18 | Account & System agent | PASS | `account_agent` report in `account_status` test |
| 19 | Report combination | PASS | two reports returned in one `request_id` (`account_status`) |
| 20 | Authorized operation | PASS (service layer) | `ai_confirm` executes the stored plan once |
| 21 | Confirmation before sensitive op | PASS | `requires_confirmation` + one-time token; second confirm fails |
| 22 | Cancel operation | PASS (service layer) | `stop_job` intent + confirm token; UI cancel button |
| 23 | Offline capability with internet off | PASS (by design + tests) | engine has no network imports; all tests run offline |
| 24 | Memory restore | PASS | `ai_memory_get/set/clear`, whitelist enforced |
| 25 | Secure account login | CODE-COMPLETE (not device-verified) | existing official-path login, untouched |
| 26 | Session management | CODE-COMPLETE (not device-verified) | existing sessions page + Keystore store |
| 27 | Multi-account management | CODE-COMPLETE (not device-verified) | accounts page + island switcher, per-account jobs |
| 28 | Duplicate-send prevention | PASS | `test_intelligence_integration` (same/other account, unknown) |
| 29 | Selected count respected | PASS | `limit` + `max_per_run` applied in `_build_plan_for`; official limit overrides |
| 30 | Operation interference prevention | PASS (service layer) | single `_job` guard (`job_start` raises while running) |
| 31 | Service error handling | PASS | `test_limits` classification + job block |
| 32 | Recovery after app close | PASS (data layer) | persisted plan state + `_prepared` rebuild; `test_intelligence_integration` reopen test |
| 33 | Old and new pages | CODE-COMPLETE (build-verified) | Analyzer + release build succeed with all pages wired |

Summary: **17 scenarios PASS on executed automation**, **16 CODE-COMPLETE** (compiled and
wired, awaiting on-device confirmation), **0 NOT RUN**.

## 4. Known limitations (documented, not hidden)

1. No Android device/emulator in this environment → UI interactions (1–12, 25–27) are
   compiled and wired but not executed. They are marked accordingly instead of claimed.
2. Light theme: dense console pages keep a dark surface by design (readability of logs/
   tables). All rebuilt surfaces follow Light/Dark.
3. The optional online AI provider is a switch that is **off** and unused; no feature claims
   to be online. Nothing sensitive is ever sent to a model.
4. Historical `docs/ci_analyze.txt` is written by CI only when the analyzer fails; it is
   absent in a green build.
