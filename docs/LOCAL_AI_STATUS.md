# Local AI status — what is real, what is not

This document exists because the directive requires a **real on-device language
model**. That requirement is **not met** in this delivery. Here is exactly what is
true today, why, and what a complete implementation needs.

## 1. What actually runs on the device (verified by tests)

| Layer | Implementation | Offline? | Evidence |
|---|---|---|---|
| Language detection | script + distinctive-letter analysis (fa / ar / en) | yes | `tests/test_ai.py::test_language_detection` |
| Intent parsing | normalized lexical engine (fa colloquial, en, ar) with ZWNJ/Arabic-Yeh normalization | yes | `test_intent_parsing`, `test_actions` |
| Data analysis | SQLite aggregation, indexed cross-account classification | yes | `test_db`, `test_filters`, benchmark |
| Memory | short-term context + whitelisted long-term prefs | yes | `test_ai::test_memory_no_secrets` |
| Coordination | `Art` composes Campaign + Account agents per request | yes | `test_ai` |
| App control | `ArtActionService` (theme, language, notifications, motion, navigation, stop job) | yes | `test_actions` |
| Neural LLM | **none bundled** | — | `ai_model_status` → `llm_present: false` |

`ai_model_status` is honest by construction: it lists GGUF files that really exist in
the data directory with their real byte size, and reports `llm_active: false` even
when a file is present but not loaded. The Settings → AI Model screen renders exactly
that state, including “No local LLM installed”.

## 2. Why no neural model is shipped

1. **No device to validate on.** The directive itself forbids claiming untested
   results. A GGUF runtime (llama.cpp JNI) must be validated on real ARM64 hardware
   for memory, thermals and tokens/sec; this environment has no Android device or
   emulator, and the sandbox cannot run Flutter or an NDK build locally.
2. **Weights cannot be fetched here.** Model downloads are served from hosts that are
   blocked in this sandbox (only GitHub/PyPI/npm are reachable), so no GGUF could be
   added to the repository or verified.
3. **APK size.** Even a 4-bit 1.1B Persian-capable model is ≈ 0.7–0.9 GB. That cannot
   live inside a 77 MB APK; it has to be a separate download step on the device.
4. **Persian quality.** Small (<2B) models are weak in Persian; shipping one and
   calling conversations “tested in three languages” would be a false claim.

## 3. What a complete implementation requires (concrete plan)

**Runtime**: `llama.cpp` compiled for `arm64-v8a` with `-DGGML_OPENMP=OFF`, exposed to
Kotlin/Chaquopy through a thin JNI bridge, or `llama.cpp`'s own `llama.android`
wrapper. Keep it behind the existing service boundary:

```
Flutter (chat UI)
   → bridge.py  ai_chat()
      → ai.Art  (orchestrator, unchanged contract)
         → engine/llm.py   ← new: prompt build + token stream + stop tokens
            → JNI → llama.cpp → model.gguf
```

The LLM would **only** produce text and a JSON intent draft; the existing validator
(`Art.confirm`, capability checks, limits gate) still owns execution — so the model can
never touch the database or a sensitive API directly.

**Model candidates** (must be re-verified on hardware, not assumed):

| Model | Size (Q4_K_M) | RAM needed | Persian | Note |
|---|---|---|---|---|
| Qwen2.5-1.5B-Instruct | ≈ 1.0 GB | ≈ 2.0 GB | weak–fair | fastest, best fit for 4 GB phones |
| Gemma-2-2B-it | ≈ 1.6 GB | ≈ 2.8 GB | weak | good Arabic, weak Persian |
| Qwen2.5-3B-Instruct | ≈ 2.0 GB | ≈ 3.5 GB | fair | needs 6 GB+ device |
| A Persian-tuned 7B (Q4) | ≈ 4.4 GB | ≈ 6.5 GB | good | flagship devices only |

**Device gate**: read `ActivityManager.MemoryInfo.totalMem` and
`StatFs.availableBytes`; require ≈ 2× model size free RAM and 1.2× disk. Below the
threshold the UI must show “insufficient resources” (the AI Model page is already
built to display this class of state).

**Verification that would be required before claiming it works**: tokens/sec and peak
RSS on at least one real phone, three-language conversation transcripts captured from
that device, and a cold-start latency measurement. None of that has been done.

## 4. What the user gets today

* Full offline intelligence for everything the app actually needs: campaign/account
  analysis, statistics, duplicate checks, error explanation, settings and account
  actions, memory — all local, all tested.
* Natural conversation is **template + intent driven**, not neural. It understands
  colloquial Persian commands that map to real actions (verified in `test_actions`),
  but it cannot write free-form essays or reason about arbitrary topics. That gap is
  reported here instead of being hidden behind “AI”.
* The AI Model screen states this plainly on the device.

## 5. Decision needed to continue

Enabling the neural model requires: (a) a downloadable artifact step on the device
(GitHub Release asset for the GGUF + checksum), (b) an NDK build of llama.cpp in CI,
(c) a real device for the acceptance run. Once those are available, the integration
points listed above are the only files that change — the orchestrator contract,
confirmation gate and service layer stay intact.

## Update — stage B/C engine (2026-12-20)

Implemented and tested (offline, no cloud API):

| Layer | File | State |
|---|---|---|
| NLU (fa/en/ar, ۰-۹ & ٠-٩ digits) | `python/xart/local_engine/nlu.py` | working |
| Retrieval over the versioned KB | `retrieval.py` | working |
| Planner (intent → registered tool) | `planner.py` | working |
| Executor with result verification | `executor.py` | working |
| Layered memory (short/long/operational/knowledge) | `memory.py` | working |
| GGUF manager + llama.cpp JNI contract | `llama.py` | waiting for a model file |

Evidence: `tests/test_local_engine.py` runs six conversations with **every socket
connection blocked** and still answers, in all three languages, from real database
values. `llm.present`/`llm.active` stay `false` until a real `.gguf` file is present and
`libxart_llama.so` loads — that is deliberate: the status screen never claims a neural
model that is not there.
