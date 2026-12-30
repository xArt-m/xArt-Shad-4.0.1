# Stage E — status with evidence

Everything below is a result of a command that ran, and each number can be
reproduced. Nothing in this file is a promise: what has not been verified is
listed as **not verified** at the end.

Last updated after commit `7cb2165` on `arena/c3cb02f0-xart-shad-4-0-1`.

## 1. Tests that run and pass

Local: `python3 tests/test_*.py` → 22 suites, all green.

| suite | cases | what it proves |
|---|---|---|
| `test_planner_safety.py` | 18 files → 230 assertions | 100 fa + 50 en + 50 ar sentence→intent, multi-step, tool safety |
| `test_account_ops.py` | 24 | account lifecycle through real resolver + registry |
| `test_account_matrix.py` | 50 | the §14 account-management matrix (add/login/import/select/open/details/status/reconnect/remove/list/default profile) |
| `test_missing_account.py` | 32 | ghost and ambiguous references never get an action or a token |
| `test_invalid_tool.py` | 30 | unknown tools, ghost accounts, bad arguments, permission surface |
| `test_confirm_reject.py` | 35 | sensitive ops need a one-time token; reject/replay does nothing |
| `test_memory_layers.py` | 50 | memory layers: trust, expiry, corrections, unfinished ops, credential refusal, references |
| `test_memory_bridge.py` | 7 | the app can read/manage/delete memory; secrets refused at the bridge |
| `test_multistep.py` | 30 | real clause splitting, dependency hand-off, stop-at-first-failure, honest refusal |
| `test_bulk_send.py` | 30 | ledger claim/finalize, cross-account gate, unknown never resent, crash recovery, campaign lock |
| `test_account_health.py` | 27 | post-login verification profile, unknowns named, DB counts, state-driven suggestions |
| `test_model_download.py` | 12 | resumable SHA-256-verified download over a real HTTP server |
| others (`db`, `ai`, `brains`, `llm`, `local_engine`, `limits`, `filters`, `idempotency`, `actions`, `localization`, `intelligence_integration`, `bridge`) | 118 | pre-existing behaviour, still green |

CI (`Dart and Python checks`, run **52865576758**, success): all Python suites +
`flutter test` (7 widget tests) + `flutter analyze` with **0 errors**.

Generated matrices (produced by the runs, not typed): `docs/TEST_MATRIX_MEMORY.md`,
`TEST_MATRIX_MULTISTEP.md`, `TEST_MATRIX_ACCOUNTS.md`, `TEST_MATRIX_MISSING_ACCOUNT.md`,
`TEST_MATRIX_INVALID_TOOL.md`, `TEST_MATRIX_CONFIRM.md`, `TEST_MATRIX_BULK_SEND.md`.

## 2. Entry scene (E2) — rebuilt from scratch

`lib/onboarding/art_onboarding.dart` is new. The old scene (rain, door, extra
beats, artificial character motion) is gone; nothing from it is referenced.

One page, one story: room fades in → Art present, breathing → name typed by the
user → the welcome text is *written* (one animation controller, character
reveal) → the whole surface fades to black → **the same page** becomes Loading
(hold ≥ 2.2 s while `app.refreshAccounts()` really runs) → handover, name kept.
Consent is preserved: if the current terms are not accepted the gate follows the
scene instead of being skipped.

Widget-test coverage of the shared motion/popup layer: `test/popup_system_test.dart`
(open/close 20 cycles, barrier dismiss, Back dismiss, tag de-duplication,
on-screen clamping, RTL, reduced motion).

## 3. Popup system (E3)

One engine: `showArtBubble` in `lib/design_system/ds.dart` (scale+fade from the
touch point, reverse on close, barrier + Back dismissal, `tag` de-duplication so
rapid taps cannot stack, safe-area clamping), used by `confirmDialog`,
`showGlassSheet`, the logout confirmation and the Art chat menu. Motion values
live in `lib/design_system/motion.dart` and are used app-wide.

## 4. Art Mother: accounts, memory, planning

* Account targeting is resolver-backed: an explicit reference beats the screen
  hint, a ghost reference stays a ghost (`NO_ACCOUNT`), «حساب قبلی» no longer
  silently means the active account, possessive ordinals («دومم») resolve.
* Bulk default profile is real: `update_default_profile` (sensitive) returns the
  scope + a confirmation, never applies silently.
* Memory (`python/xart/memory.py`) has layers with confidence, source, dates and
  expiry; credentials are refused (`SecretRejected`) at the storage layer and at
  the bridge; the user can list, delete one entry, clear a layer or wipe.
* Multi-step: the fast layer splits real clauses («و بعد»، «سپس»، "and then"، «ثم»),
  inherits ellipsis («… و اکانت دوم رو»), passes the account a step resolved to the
  next step, stops at the first failure, and refuses the whole chain when a step
  cannot be planned — nothing is half-executed.

## 5. Post-login verification and suggestions

`python/xart/account_health.py` + `m_account_verify` / `m_accounts_verify` /
`account_profiles` / `art_suggestions`:

* every account gets a profile from DB truth (ledger states per kind, official
  limits, last success/failure, last operation) plus an optional live probe;
* an account is `complete` only when connection, session, send capability and
  limit were all really answered; otherwise `partial` with the missing fields
  named (`unknown_fields`, `verification_reasons`) — never "ready";
* send capability is never assumed: only an explicit test send can prove it;
* chat suggestions are computed from that state (unverified accounts, blocked
  accounts, failed/unknown sends, a running operation) and each one says why.

Accounts page shows the level per account, verifies every account right after a
login, and offers a manual verify action.

## 6. APK size (E12) — measured

| | bytes | MB |
|---|---|---|
| stage D APK (model inside) | 590,972,304 | 591 |
| current APK (weights detached) | 99,294,279 | 94.7 |
| model bundle (release asset) | 491,400,032 | 468.6 |

SHA-256 of the APK from run **52864378507** (commit `dcffc67`):
`57bfc3903426adbc98f9636aa4b81f3b4822221d496b32baa38e597258401e0a`.
The release `v5.0.2` now carries `app-release.apk`, `apk_sha256.txt`,
`model-manifest.json` and the GGUF; the CI gate fails if a `.gguf` is inside the
APK. A rebuild from the latest source was triggered after this table was written.

## 7. Not verified (stated, not hidden)

* **No real-device run of this build.** No phone is attached to this
  environment, so nothing here claims a device benchmark, RAM figure or
  animation smoothness on hardware.
* **No real Shad login/send** was performed: no credentials are available here.
  The login and send code paths are tested with the real local code but against
  no live service, so "login works on the platform" is unproven.
* The local GGUF model was not run on a phone in this stage; the download,
  verification and install path is tested, model quality is not.
* Popups and the entry scene are covered by widget tests, not by a human eye on
  a device; frame-level smoothness remains a device check.
