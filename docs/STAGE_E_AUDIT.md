# Stage E — audit (E1)

Dated 2026-12-20. Every claim below points at the file that proves or disproves
it. "Decorative" means the UI exists but nothing real happens behind it.

## 1. What the app really is today

| Area | State before Stage E | Evidence |
|---|---|---|
| Python core (DB, send ledger, operations, brains, tools) | real, tested | `python/xart/`, `tests/test_brains.py`, `tests/test_idempotency.py` |
| Art Mother — NLU layer | real but phrase-based; **no account-lifecycle intents at all** | `python/xart/ai.py::_INTENTS` (no add/login/select/remove before this stage) |
| Art Mother — neural layer | real planner over llama.cpp, but **single-tool only** and blind to account identity | `python/xart/llm_brain.py::handle` |
| Bridge login flow | real (`login_begin/state/submit/cancel`, `restore_session`, `logout`) | `python/xart/bridge.py` |
| Accounts UI | real (add/login/info/logout) | `lib/pages/accounts.dart` |
| Settings | real but flat; AI page real | `lib/settings/art_settings_page.dart` |
| Popups | **ad-hoc**: `showDialog`, `showModalBottomSheet`, one `PopupMenuButton` | `lib/widgets/common.dart`, `lib/shells/obsidian_shell.dart` |
| Entry animation | cinematic but **off-spec**: rain, a door that opens, several scene beats | `lib/onboarding/art_onboarding.dart` (6 animation controllers, `_door`, `_flash`, rain painter) |
| APK size | **591 MB** because the GGUF is inside the APK | `docs/apk_sha256.txt` (run 52831624603) |

## 2. Real defects found by this audit (and what happened to them)

1. **No account operations at all.** Art could describe accounts but could not
   add, select, open, reconnect or remove one. → fixed this stage: 8 registered
   tools, a resolver, and Dart action handlers (`open_login`, `open_account`,
   `reconnect_account`, `remove_account`).
2. **Ghost accounts were executable.** `scan_account(account="acc_ghost")`
   returned `ok` with zeros. That violates "never assume 0 without a source" and
   "never fabricate an account". → fixed in `ToolRegistry.call`: any `account`
   argument is validated against the real registry.
3. **A multi-step request could silently half-run.** → the planner now refuses
   the *whole* chain if any step is invalid (`invalid_step`), and stops at the
   first failing step (`failed_at`) with no invented continuation.
4. **`greeting` matched inside English words** (`"why is **th**is account…"` hit
   the `hi` key). → short ASCII keys now require word boundaries.
5. **"آمار همه" was answered as single-account stats.** → an all-scope
   (`همه / all / كل`) composite intent now wins and uses the real all-account
   report.
6. **Conversation memory never reached the model** (a `short(6)` call on a dict,
   swallowed by `except`). → `ArtMemory.context()` + prompt block; fixed in
   stage D, now covered by tests that fail if the block disappears.
7. **Model inside the APK.** → CI no longer bundles the GGUF; it publishes a
   `model-manifest.json` + the GGUF as release assets and the app downloads it,
   resumably and hash-verified (`python/xart/model_download.py`, 12 tests).
8. **`llm_status` vs UI drift risk.** The AI page now also shows the download
   state, so "installed but not loaded" can never look like "active".

## 3. What is still open (stated plainly, not hidden)

* **Entry animation is not rebuilt yet** (E2) and **popups are not unified yet**
  (E3). The spec is recorded in `docs/STAGE_E_PLAN.md`; until it is implemented
  and built by CI, these two items stay open.
* **No device.** Every UI/animation/perf claim in this stage is
  "compiles + analyzer clean", never "verified on a phone".
* **Real Shad access test** (login, scan, history depth) still not performed —
  no credentials, no device.
* **Concurrent send UI** (E7) is not redesigned yet; the operation engine behind
  it is real and tested.

## 4. Test surface after E1+E4+E12 (this turn)

| Suite | Tests |
|---|---|
| db, ai, limits, filters, actions, localization, brains, idempotency, local_engine, intelligence_integration, llm, conversation_fa, account_ops, planner_safety, model_download | **210 unittest tests** |
| `test_bridge.py` | 15 assertions (script) |

The trilingual suites (`test_planner_safety.py`) contain **100 Persian, 50
English and 50 Arabic** sentences that assert routing and refusal behaviour
through the real router. They are wording-tolerance tests, not neural
comprehension tests, and the report says exactly that.
