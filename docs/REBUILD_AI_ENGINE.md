# Rebuild of the AI / chat / accounts / sending core — what is real today

This file is the working map of the rebuild order the mandate fixed. Every
"done" line names the code and the test that proves it. Nothing here is a plan
dressed as a result: the sections marked **pending** do not exist yet.

Branch: `arena/c3cb02f0-xart-shad-4-0-1`. Latest engine commit: `f942d60`.

## 1. Priority 1 — per-contact send record and detection engine  **DONE**

`python/xart/delivery.py` (new) owns the answer "what did this person actually
receive, and what is still owed".

Schema (created automatically for existing databases):

| table | why it exists |
|---|---|
| `campaign_texts` | the campaign's main and confirmation text, each with its own id — a delivery can never be credited to the wrong body |
| `contact_deliveries` | one row per `(campaign, text, guid, kind)`: state, reachability group, attempts, reason, server message id, operation id, first/last attempt, last check |
| `campaign_refreshes` | the audit of every "update with AI" run, with the full report that was shown |

The nine states are the ones the mandate names: `pending`, `sending`, `sent`,
`failed`, `unknown`, `unreachable`, `restricted`, `confirmed`, `skipped`.
`sent` is written only when a caller reports a confirmed success; a lost
connection produces `unknown` and stays unknown until a person decides
(`resolve_unknown`: retry / assume_sent / skip, each audited).
`confirmed` can only be written for someone whose main row is `sent`.

## 2. Priority 2 — main vs confirmation separation  **DONE**

`queue(kind="main")` returns the people still owed the main text.
`queue(kind="verify")` joins the main row and keeps only `main.state == 'sent'`
with the verify row still owed. A person who never received the main text cannot
be claimed for verification — enforced in `claim()` as a database rule, not in a
screen. Confirmed people leave the verify queue.
Proof: scenarios 1 and 2 of `tests/test_delivery_engine.py` (53 assertions,
`docs/TEST_MATRIX_DELIVERY.md`).

## 3. Priority 3 — duplicate prevention that survives a crash  **DONE**

* Idempotency key: `campaign | text | guid | kind`, unique index.
* `claim()` is `UPDATE ... WHERE state IN ('pending','failed')`; the loser gets
  `state_sent` and cannot transmit. Two workers, a retried callback and a second
  queue all lose in SQLite, not in a Python `if`.
* `recover()` turns every `sending` row into `unknown` on start/preview/refresh
  and writes an audit row; those people are excluded from the queue, so a restart
  never resends blindly.
* The real send loop in `bridge.py` claims in the engine before each send and
  records the proven outcome (sent / failed / unknown / restricted).
Proof: `S1.07`, `S1.10`, `S1.12`, `S3.30`–`S3.39`.

## 4. Priority 4 — unreachable contacts detected, not guessed  **DONE**

Seven groups, computed from real evidence (`classify_reach`): `reachable`,
`no_private_chat`, `privacy_blocked`, `invalid_id`, `network_unknown`,
`official_restriction`, `previously_sent`. Counters are separate and queryable,
with per-group contact lists, search and paging (`m_delivery_contacts`).
Malformed guids are rejected by shape; an opt-out is `privacy_blocked`; a limit
error becomes `restricted`; nothing unknown is promoted to a verdict.
Proof: `S4.40`–`S4.49`.

## 5. Priority 5 — the "update status and stats with AI" button  **ENGINE DONE, SCREEN PENDING**

Engine + bridge + tool are real: `delivery.refresh()` re-reads contacts, history
and confirmations, re-derives every state, recovers interrupted rows, counts,
stores the report and returns it; `m_delivery_refresh` and the tool
`refresh_campaign_stats` call it and audit it. It is *not* a re-display: a send
written by another code path appears after the refresh (test `F.63`).
The screen that hosts the button does not exist yet — see section 12.

## 6. Priority 6 — prepared commands wired to real operations  **TOOLS DONE, UI PENDING**

The tool layer has real, validated tools: `refresh_campaign_stats`,
`get_campaign_report`, `get_delivery_queue`, `get_delivery_groups`,
`get_unknown_deliveries`, `resolve_unknown_delivery`, `confirm_recipient`,
`prepare_campaign_send`. A ghost campaign raises `NO_CAMPAIGN` instead of
returning zeros.
The category-based command sheet in the chat (§3 of the mandate) is not built
yet.

## 7. Priority 7 — ChatGPT-style chat screen  **PENDING**

Not started. The current page is still the previous one.

## 8. Priority 8 — real file access and model install  **PARTIAL**

GGUF import through Storage Access Framework, SHA-256 verification, resumable
download and the "no weights inside the APK" build exist from stage D/E
(`tests/test_model_download.py`, 12 cases). Picking arbitrary TXT/JSON/CSV/PDF
from the chat's `+` menu is not built yet.

## 9. Priority 9 — speed, memory, UX  **PARTIAL**

Refresh of 50 contacts stays under 500 ms (`F.65`); the 10k-contact benchmark
still runs (`tests/test_intelligence_integration.py`). Device-level numbers do
not exist and will not be invented.

## 10. Priority 10 — full test and release  **PENDING**

No release is claimed. See section 12 of this file for the honest gaps.

## 11. What changed in the database

Three new tables (`campaign_texts`, `contact_deliveries`, `campaign_refreshes`)
plus two indexes; `ShadDB._init_schema` creates them on an existing file, so no
manual migration is needed. Nothing was dropped: `message_history`, `send_ledger`
and `phone_confirmations` keep working, and the engine mirrors its outcomes into
them so older screens do not lie.

## 12. Honest gaps (blocking a "finished" claim)

1. Chat screen, `+` menu, command sheet, stats screen and the AI-refresh button
   are **not built** — the engine and the tools behind them are.
2. No device run of this build: no APK was produced from `f942d60` yet, so there
   is no fresh size or hash to report.
3. Real Shad login/send was never executed here (no credentials, no live session),
   so the transport path is exercised only against the local code and tests.
4. Reply analysis is conservative and text-based (`_classify_reply` with explicit
   evidence and confidence); it is not a language model judgement, and it refuses
   to confirm without a confirmation cue.
5. Voice input is deliberately absent (the mandate asked for that).
