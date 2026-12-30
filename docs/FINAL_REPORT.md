# Stage D — final report (15 items)

Everything below is either **measured** (with the file/run it came from) or marked
**NOT MEASURED**. No item is claimed complete because it compiled.

| # | Item | Result | Evidence |
|---|---|---|---|
| 1 | Exact model name | `Qwen2.5-0.5B-Instruct`, GGUF **Q4_K_M**, ChatML template, Apache-2.0 | `docs/llm_model.info`, `docs/llm_bench.json` |
| 2 | Model size | **491,400,032 bytes** (468.6 MiB), SHA-256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db` | `docs/llm_bench.json`, APK zip listing |
| 3 | Runtime size | `libxart_llama.so` = **6,412,568 B** (arm64-v8a), 7,181,968 B (x86_64); llama.cpp `627e27c6` | `docs/apk_contents.txt` |
| 4 | RAM used | **598–600 MB** peak RSS while generating (desktop runner, model mmapped) — **phone: NOT MEASURED** | `docs/llm_bench.json` |
| 5 | Load time | **183–195 ms** model load, 15–17 ms context (desktop runner) — **phone: NOT MEASURED** | `docs/llm_bench.json` |
| 6 | Response time, 3 languages | fa: 48 tok in 1 950 ms (18.6 tok/s) · en: 24 tok in 420 ms (56.8 tok/s) · ar: 16 tok in 263 ms (56.3 tok/s) — prefill 386–760 ms, desktop runner. **Phone: NOT MEASURED** | `docs/llm_bench.json` |
| 7 | Offline test | Model is **inside** the APK (`assets/models/…gguf`), copied once to app storage; runtime makes no network call; the Python layer was exercised with **all sockets blocked** (`test_local_engine`). **Airplane-mode run on a phone: NOT PERFORMED** | `docs/apk_contents.txt`, `tests/test_local_engine.py` |
| 8 | Test count | **179 unittest tests + 15 bridge assertions = 194 checks**, all passing. Breakdown: db 8, ai 8, limits 10, filters 10, actions 7, localization 7, brains 26, idempotency 16, local_engine 19, integration 3, llm 25, conversation_fa 15 (+ bridge script 15) | `docs/TEST_REPORT.md` |
| 9 | Real Sentinel test | **NOT PERFORMED against Shad** (no device/credentials in this environment). What is proven offline: 1000-contact scan, unknown ≠ not-sent, exclusion of previous main recipients, persistence across reopen, per-account isolation (`test_brains.py`, 26 tests) | `docs/TEST_REPORT.md` §1 |
| 10 | Insight result | All-account report built from the local DB, delivered in chat and callable by Art (`generate_report`); unprovable values are `null`, never `0`; last-check time and completeness included | `test_brains.py`, `python/xart/brains/insight.py` |
| 11 | Guardian result | Versioned KB (7 sourced entries) + error classification (definitive / temporary limit / network / login / unknown); refuses to invent a send ceiling; no bypass documentation | `test_brains.py`, `python/xart/knowledge/shad_kb.json` |
| 12 | Real UI status on device | **NOT TESTED on hardware** — no Android device/emulator available. What is real: the APK builds, the analyzer passes, and the AI Model screen renders only measured state (size, SHA-256, ctx, load ms, RSS, load/unload/benchmark) | CI run `52831624603`, steps 16–17 |
| 13 | Final APK | `app-release.apk`, **590,972,304 bytes**, version `5.0.2+502`, package `com.xart.shad` | GH Release `v5.0.2` asset |
| 14 | SHA-256 | `fd47511bf1999dd62c80c91c1852c38b8d54c0ed374e6ee6375a0b8ffe22bd4e` (confirmed twice: `docs/apk_sha256.txt` and GitHub's own asset `digest`) | `docs/apk_sha256.txt` |
| 15 | Commit + release | build commit `bcd7bdc20bf9ec8c282592367cc194087853b75c`; docs commit `58dd96f`; release `v5.0.2` → https://github.com/xArt-m/xArt-Shad-4.0.1/releases/tag/v5.0.2 | CI run `52831624603` |

## What the model actually does inside Art

1. **NLU first** — the deterministic trilingual engine answers the intents it knows
   confidently. The model is not in that path at all.
2. **Model plans** everything else: it receives the tool catalogue (20 tools) plus the
   working memory (recent turns, ordered ids of the last list, last tool + account) and
   must return strict JSON `{tool, args, say}`.
3. **Validation** — unknown tools are rejected; account ids that do not exist are
   corrected to the active account or refused; `sensitive` tools come back as a plan
   that requires explicit confirmation; JSON-echo answers are replaced by the
   deterministic grounded sentence.
4. **Answer** — the tool runs against the real local DB, then the model is asked once
   more with the real result to phrase it in the user's language; if that fails, the
   deterministic sentence (which contains only real numbers) is used.
5. **No model / no runtime / bad JSON / timeout** → the NLU path answers. The app never
   claims a model is active when it is not: `llm_status` reports `present`, `active`,
   `reason`, bytes, SHA-256, ctx, load ms and RSS.

## Known gaps, stated plainly

* No Android device was available: **no UI interaction, no inference, no RAM figure
  from a phone**. Items 4, 5, 6, 7 and 12 are desktop or "not performed".
* **0.5B Persian is weak**; the benchmark's Persian sample is shallow. The planner's
  job is short and schema-shaped, but fluent Persian conversation is not proven.
* **Shad API history depth is Unknown**; older sends stay `unknown` — never `0`,
  never "not sent".
* Stage D changed the shell size: the APK grew from 77.6 MB to **591 MB** because the
  model ships inside it.
