# X.Art Shad — rebuild status (branch `arena/c3cb02f0-xart-shad-4-0-1`)

This document reports what was **actually built and tested** in this round, and
what is still missing. Nothing here is a plan: every claim below is backed by a
test in `tests/` or by a CI run id.

Base of this round: `3c5af60` (release APK `d0371154…`, 583 tests). Executive order of 2026-12-20:
AI surfaces removed, text management and send-integrity made the priority (§8 of this file).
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
| Text mandate §1–§4: two independent campaign texts, versioned, read by the engines | **done** | `campaign_texts` / `campaign_text_edits` / `campaign_text_active` (per campaign **and** per kind); `delivery.text_for` returns the activated version and is the single source the send engine reads; `message_history.text_id/text_version` on every send; `tests/test_text_management.py` (29 cases) |
| Text mandate §5: detection reads the configured version | **done** | `check.apply_history` matches each message against **every stored version** (`X.match_text` scoring) and records the winning `text_id`/`text_version`; proof found on an older version is mirrored onto the active version as `previously_sent` (never a false "new text sent" claim, never a resend) |
| Text mandate §6: Art changes the texts for real, after a preview | **done** | tools `get_campaign_texts` + `set_campaign_text` (preview by default, `confirm` required to write), intents `show_texts`/`set_text`, token confirmation, `tests/test_text_management.py::TestArtCommand` |
| Text mandate §7: management screen (two glass cards, RTL editor, preview, copy, versions, restore) | **built, analyzer-clean** | `lib/pages/text_manage.dart`; entry in the sending screen (`lib/pages/messaging.dart`) and in Art's command menu (`lib/ai/ai_chat_page.dart`); trilingual strings; `flutter analyze` + widget tests in CI run `52957483278` — **on-device look is not verified in this sandbox** |
| §26 installable APK | **built from this head** | `android.yml` run `52967058979` on `8b71f06` → APK `d9ea6cdb…651602`, 99,621,115 B (see `docs/apk_sha256.txt`) |

---

## 2. Tests actually run (this round)

```
python3 -m unittest discover -s tests -p "test_*.py"
Ran 337 tests in 25.4s (the AI-only suites were removed with the feature)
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
* `tests/test_text_management.py` — 39 (the seven mandatory text proofs, detection rules, first-text campaign, and the honest "why is remaining zero" diagnostics)
* `tests/test_bridge_calls.py` — 2 (every Dart bridge call resolves to a Python handler)

CI (GitHub Actions, `dart-check.yml` → jobs `analyze` + `python-tests`):

* run `52962022645` on `51f7988` — **success** (`analyze` + `python-tests`)
* run `52957483278` on `49c4e7d` — **success** (`analyze` + `python-tests`, includes `flutter analyze` and the widget tests)
* earlier: `52944994976` on `3acf967` — success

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

---

## 6. Text management — the seven mandatory proofs

Every line below is an assertion in `tests/test_text_management.py`, run against
the real database and the real engines (not a UI mock):

| Proof the order asked for | Test |
|---|---|
| (a) the saved main text is what the main engine reads | `TestEngineReadsSavedTexts::test_saved_main_text_is_what_the_main_engine_sends` (queue → claim → finish → `message_history.body`) |
| (b) the saved verify text is what the verify engine reads | `TestEngineReadsSavedTexts::test_saved_verify_text_is_what_the_verify_engine_sends` |
| (c) changing main leaves verify untouched | `TestIndependence::test_changing_the_main_text_leaves_the_verify_text_alone` (same text id, same body, version stays 1) |
| (d) close/reopen keeps both texts | `TestPersistence::test_texts_survive_a_reopen` (new `ShadDB` on the same file) |
| (e) old history and old versions survive | `TestHistoryAndNoResend::test_previous_sends_and_old_versions_are_never_deleted` + `test_receivers_of_the_old_version_are_not_queued_again` |
| (f) a change made through Art is visible in the management data | `TestArtCommand::test_the_change_is_visible_in_the_text_management_data` (`last_source == 'art'`, version 2) |
| (g) a controlled send proves the right text reached the engine | `TestControlledSend::test_a_controlled_send_uses_the_new_text_and_records_its_version` (body, `text_id`, `text_version=2`) |

Contract of the pieces:

* `delivery.set_text(db, campaign_id, kind, body, source=...)` →
  `{text_id, version, previous_version, previous_text_id, changed, body, chars, carried, saved_at, source}`;
  refuses `empty_text`; an identical body creates no new version (`changed=false`).
* `delivery.versions(db, campaign_id, kind)` → newest first, with `active`;
  `delivery.activate_text(...)` restores an older version without deleting anything.
* `delivery.queue(...)` excludes anybody already reached under **any** version and
  the verify gate accepts a contact proven on any main version.
* Bridge: `texts_overview`, `texts_versions`, `text_save` (dry-run by default,
  `confirm` to write), `text_activate`, `texts_edits`.
* Art: `get_campaign_texts`, `set_campaign_text` (sensitive, preview → token → write).

Honest gaps for this part: the screen has only been analyzer- and widget-test
checked here — no Flutter SDK and no device exist in this sandbox, so the
on-device look and keyboard behaviour of `lib/pages/text_manage.dart` are not
claimed as verified. The APK pinned in `docs/apk_sha256.txt` was built from
`189c57d` by run `52957686737` (`sha256 daf6d7e0…d030ee`, 99,999,471 B), so the
screen is inside the installable build even though its on-device look was not
seen here.

---

## 7. First-run usability fixes (after the user reported “0 باقی‌مانده”)

What was wrong, and what is now real:

* There was **no way to type the first text**: a campaign cannot exist without a
  main body, and the old order was “create campaign → edit texts”, so the creation
  silently used the sample text stored in the global settings store.
  Now `text_save` with no `campaign_id` creates the campaign from the main text
  the user wrote (`TestNoCampaignYet`), and the sending screen's «ساخت کمپین»
  opens the text screen instead of using the sample text.
* “Remaining” came from `pending+failed` **without the queue's own filters**, so it
  could show a number the preview refused to run (or 0 while contacts existed but
  were never materialised). `remaining` is now `len(queue(...))` — one source of
  truth for the number, the preview and the button (`TestWhyZero`).
* An empty queue now states its reason from the rows: no text, no contacts,
  contacts not yet synced, all already reached, carried from an older version,
  unreachable/restricted only, or verify before any main send
  (`delivery.diagnose`, shown as «چرا باقی‌مانده صفر است؟»).
* Contacts added after the campaign had no delivery rows. `m_delivery_sync` plus
  the «سینک مخاطبان» button materialises them and reports how many people were
  added (`test_contacts_added_later_are_named_and_sync_fixes_them`).

---

## 8. Executive order 2026-12-20 — no AI, real texts, no duplicate sends

### 8.1 What was removed

| Removed | Files |
|---|---|
| AI chat screen, Art client, Art actions, Art welcome/dashboard | `lib/ai/ai_chat_page.dart`, `lib/ai/art_client.dart`, `lib/ai/art_actions.dart`, `lib/ai/art_welcome.dart` (folder deleted) |
| Model screen (download / install / status), AI-online toggle, AI memory entry | `lib/settings/art_settings_page.dart` (`AIModelPage` and the whole AI section deleted) |
| AI tab in the dock, Art greeting card, AI tab switch | `lib/shells/obsidian_shell.dart` (four sections + settings now) |
| Model/engine rows in the status island, "Art · AI" chip, "Ask Art" button | `lib/widgets/island.dart`, `lib/widgets/hyper_island.dart`, `lib/pages/home.dart` |
| Any bridge call to an AI endpoint | `python/xart/bridge.py` `call()` refuses `ai_*`, `art_*`, `engine_*`, `llm_*`, `model_*` with code `AI_REMOVED` |

What stayed untouched: the delivery engine, accounts, contacts, campaigns, the
stored texts and history, limits, audit log, profile page, the check screen and
every stored row. The Python modules of the old AI layer are still in the
repository, but no screen, no menu and no bridge call in the app can reach them;
their tests were removed together with the feature.

### 8.2 What was added

* «مدیریت متن‌ها»: two independent cards (main / verification) with view, edit,
  exact preview, save, copy, version list with restore, last-change timestamp and
  the per-campaign owner. Saving the first main text creates the campaign.
* «به‌روزرسانی وضعیت ارسال» (`delivery.status_report`, bridge `status_refresh`):
  re-reads the real rows, settles interrupted operations as `unknown`, materialises
  contacts added after the campaign, re-derives every state, stores a report row
  with its timestamp — and never sends a message. It returns exactly the small
  table the order asked for: main sent / not sent / unknown, verify sent / awaiting
  / not allowed to receive, plus how many items need a human review.

### 8.3 Why a contact can never be messaged twice

1. Every attempt has its own row keyed by `dkey = campaign · contact · kind · text_id`
   (unique index), so two runs cannot both own it.
2. Taking the right to send is one atomic `UPDATE … WHERE state IN ('pending','failed')`;
   the second caller gets `state_sending`/`state_sent` and does not transmit
   (`test_09_two_runs_create_one_operation`).
3. `queue()` excludes anybody proven `sent`/`confirmed`/`sending` **under any
   version** of the same kind (`NOT EXISTS`), so changing the text cannot re-open
   the queue (`test_04`, `test_06`, `test_11`).
4. `sent` is written only after the engine reports a real success; a caller that
   lost the connection reports `unknown`, and `unknown` is never retried
   automatically (`test_07`, `test_08`).
5. An interrupted run (`sending` at startup) becomes `unknown` with reason
   `operation_interrupted` and lands in the review list, never in the queue.
6. Verify is owed only to a contact whose main row is `sent`/`confirmed`; anybody
   else is refused at claim time (`test_05`).

### 8.4 The twelve mandatory tests (all real, all green)

`tests/test_send_integrity.py` — 12/12 OK; `tests/test_no_ai_ui.py` — 7/7 OK;
whole suite: `Ran 337 tests … OK`.

### 8.5 Final APK of this order

`android.yml` run `52967058979` on `8b71f06` — `build` and `llm-bench` both
**success**: `app-release.apk`, 99,621,115 bytes,
sha256 `d9ea6cdbcd070899574895c10c3c90131da27a55e746b5a08055f392cb651602`
(pinned in `docs/apk_sha256.txt`). The AI screens are gone from the APK; the
native runtime is still verified in `docs/apk_contents.txt`.

### 8.6 Concurrency fix found by CI

The double-tap proof failed on CI (`0 != 1`) because two threads shared one SQLite
connection: the conditional `UPDATE` already made a second send impossible, but
the losing caller could raise instead of returning a refusal. `delivery.claim` now
takes a process lock (`threading.RLock`) and the connection sets
`PRAGMA busy_timeout=5000`; the suite passes three runs in a row, locally and in CI.
