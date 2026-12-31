# X.Art Shad — rebuild status (branch `arena/c3cb02f0-xart-shad-4-0-1`)

This document reports what was **actually built and tested** in this round, and
what is still missing. Nothing here is a plan: every claim below is backed by a
test in `tests/` or by a CI run id.

Base of this round: `3c5af60` (release APK `d0371154…`, 583 tests).
Head: the commit that carries this file.

---

## 1. What changed, by requirement

| Requirement | State | Proof |
|---|---|---|
| §3 Art as an independent space, no bottom nav inside chat | **done** | `lib/shells/obsidian_shell.dart` pushes `ArtChatPage` as a route (`_openAi`), the tab strip is not built behind it; the old `IndexedStack` AI slot is gone |
| §3/§11 composer, keyboard, title wrapping | **done** | chat header is `maxLines: 1` + `softWrap: false` (no vertical letter-by-letter title); `resizeToAvoidBottomInset: true`; composer is the last child above `SafeArea`; bubbles use `EdgeInsetsDirectional` so RTL mirrors |
| §4 welcome flow (name once, greeting, date/time, dashboard) | **done** | `lib/ai/art_welcome.dart` + `m_profile_name` (persisted, 40-char cap, control chars refused) + `tests/test_dashboard.py` (name roundtrip, trim, refusal, reopen) |
| §5 live dashboard with a source for every number | **done** | `m_art_dashboard` in `python/xart/bridge.py`; `tests/test_dashboard.py` — 14 cases (real numbers, confirmations, unknown ≠ failed, no-campaign honesty, texts, refresh timestamp, model honesty, two campaigns summed, empty accounts) |
| §5 "every number opens real details" | **done** | dashboard cells push `AccountsPage` / `ContactsPage` / `AccountCheckPage` |
| §7/§8 app control by Art (theme, language, notifications, motion) | **done before, extended** | `ACTION_INTENTS` + `art_actions.dart`; new commands `روز شه` / `شب شه` / `حالت شب` / `حالت روز` |
| §8 text size as a real setting | **done this round** | `AppState.fontScale` (persisted 0.85–1.30, applied via `MediaQuery.textScaler`), settings slider, commands `فونت رو بزرگ کن` / `فونت رو کوچک کن` / `فونت پیش‌فرض`, `tests/test_actions.py::test_font_size_commands_are_real_bounded_actions` |
| §9 Shad profile management (read, preview, apply, verify) | **done** | `m_shad_profile`, `m_shad_profile_update` (dry-run default, confirm required, per-account results, re-read from server), `lib/pages/shad_profile.dart`, `tests/test_shad_profile.py` — 15 cases |
| §13 fifteen-step per-account check | **done** | `python/xart/check.py`, bridge `m_account_check`, screen `lib/pages/account_check.dart`, tests `test_account_check.py` (18) + `test_check_bridge.py` (7) |
| §15 accurate stats, totals consistent | **done** | step 14 computes total = delivered + remaining by construction; assert in `check.run`; `test_the_report_has_all_fifteen_numbered_steps`, `test_sixty_delivered_and_forty_remaining` |
| §16 detection engine at the root | **done** | `python/xart/detect.py` (pure), `tests/test_detect.py` — 28 cases: nim-fasele, Arabic/Persian letters, invisible chars, emoji, links, multi-line, duplicates, similar-but-unrelated, out-of-campaign, ambiguous replies, message ids |
| §16 decision stored with reason + confidence | **done** | `detections` table + `check.record_detection`; `test_every_detection_keeps_its_reason_and_confidence` |
| §14 backup restore cannot destroy a newer success | **done** | manifest-carrying backups, union merge of `sent_*`/`ver_*`, newer-on-disk files kept, legacy and version-mismatch zips refused; `tests/test_backup_guard.py` — 13 cases |
| §19 GGUF header/truncation/permission | **done** | `llm.gguf_meta` now reads magic, version, tensor/KV counters and refuses `truncated_header` / `unsupported_version` / `permission_denied`; install maps these to readable errors; `tests/test_gguf_local.py` — 17 cases |
| §19 second model load only after a memory check | **done** | `ModelManager.load` refuses with `insufficient_memory` when `MemAvailable` cannot hold it, else unloads first; `test_a_second_model_unloads_the_first_when_memory_allows` |
| §2 rebuild of all ten screens | **partial** | rebuilt this round: AI space, welcome, check, Shad profile, settings gained text size; home/accounts/contacts/messaging/reports/chat-history still carry the previous surfaces |
| §6 automatic refresh after login | **partial** | session/contact/history refresh exists; the dashboard re-reads on demand and after account change; a single orchestrated "login → full reconcile" call is not yet added |
| §10 chat: history, search, restore | **partial** | history sheet with sessions, new, clear, delete, restore; **search over old conversations is not implemented** |
| §17 five specialist layers named as one assistant | **partial** | brains exist (sentinel/insight/guardian) + memory + delivery tools; the "Art Chat / Manager / Delivery / Memory / Diagnostics" naming is not surfaced in the UI |
| §21 performance measurements on real hardware | **not done in this sandbox** | no device here; `m_llm_benchmark` is the real measurement path, run by the `llm-bench` CI job and on device |
| §23 UI tests on small/large screens, keyboards | **not done** | no Flutter SDK and no device in this environment; only static analysis and the Python suites run locally |
| §26 installable APK | **built from this head** | `android.yml` run `52949430477` on `65d14e4` → APK `bd7e8648…52adc0`, 99,917,559 B (see `docs/apk_sha256.txt`) |

---

## 2. Tests actually run (this round)

```
python3 -m unittest discover -s tests -p "test_*.py"
Ran 699 tests in 46.6s
OK
```

New suites in this round:

* `tests/test_dashboard.py` — 14
* `tests/test_shad_profile.py` — 15
* `tests/test_detect.py` — 28
* `tests/test_account_check.py` — 18
* `tests/test_check_bridge.py` — 7
* `tests/test_gguf_local.py` — 17
* `tests/test_backup_guard.py` — 13

CI (GitHub Actions, `dart-check.yml` → jobs `analyze` + `python-tests`):

* run `52944994976` on `3acf967` — **success** (both jobs)

CI runs each `tests/test_*.py` as its own process, so cross-file state leakage is
not masked; the single-process run above is stricter and also passes.

---

## 3. Engine semantics that the new code depends on

* States: `pending / sending / sent / failed / unknown / unreachable / restricted / confirmed / skipped`.
* A row only moves forward (`check._upgrade`); a proven success is never
  overwritten by history or by an older backup.
* Verify is reachable only from a proven main delivery
  (`delivery.queue(kind='verify')` joins on `m.state='sent'`).
* A reply confirms only when the verify text is in the history **and** the reply
  is explicit, or it is a direct reply (`reply_to` == verify message id). A bare
  "باشه" without that link stays `ambiguous_weak` and confirms nobody.
* `needs_check: ["server_history"]` is returned whenever the service history was
  not read; the screen and the chat reply both state it.

---

## 4. Known limitations (honest list)

1. **Server history API**: the detection engine is complete and tested, but
   whether it can read the real Shad history depends on the installed client
   library. `bridge._fetch_history` probes `get_history` /
   `get_chat_history` / `get_messages` / `load_history`; if none exists the
   answer is `history_support: "unsupported"` and the report says the server was
   not checked. This sandbox has no `darkob` package, so the probe itself is only
   covered by its "unsupported" path.
2. **Profile writes**: `update_profile` / `set_profile` / `edit_profile` are
   tried in that order. A client without a writer yields
   `unsupported_by_client`, and the UI shows it instead of a success.
3. **Ten-screen rebuild** is not complete; the visual system is shared
   (`DS`/`ArtSection`/`GlassCard`) but the old screens still use their previous
   layouts.
4. **Chat search** inside old conversations is missing.
5. **No device tests** were run here; §21/§23 require a phone.
6. **APK** from this head was produced by CI; the local sandbox cannot build
   Flutter.

---

## 5. Files added or rewritten in this round

```
lib/ai/art_welcome.dart            new  welcome + greeting + live dashboard
lib/pages/account_check.dart       new  fifteen-step check screen
lib/pages/shad_profile.dart        new  Shad profile read/preview/apply
lib/ai/ai_chat_page.dart           rewritten header, menu (+6 real entries), RTL padding, entry view
lib/shells/obsidian_shell.dart     AI tab is a pushed route; decorative rain removed
lib/core/state.dart                fontScale (persisted, bounded)
lib/main.dart                      textScaler applied globally
lib/settings/art_settings_page.dart text-size slider
python/xart/detect.py              new  detection engine (pure)
python/xart/check.py               new  fifteen steps, detections table, saved reports
python/xart/bridge.py              dashboard, profile, check, backup guards, GGUF install guards
python/xart/ai.py                  account_check intent, theme day/night phrases, font commands
python/xart/tools.py               account_check tool
python/xart/llm.py                 strict GGUF header, memory-aware second load
python/xart/store.py               append_line repairs a missing newline boundary
tests/test_dashboard.py            new
tests/test_shad_profile.py         new
tests/test_detect.py               new
tests/test_account_check.py        new
tests/test_check_bridge.py         new
tests/test_gguf_local.py           new
tests/test_backup_guard.py         new
```
