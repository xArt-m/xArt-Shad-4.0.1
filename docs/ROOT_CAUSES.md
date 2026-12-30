# Root-cause analysis of the two reported defects

Both defects were reproduced from the report and traced in code — not patched at
the symptom level.

## Defect 1 — the board shows `Welcome to X.Art, %s.`

**Symptom**: the welcome board rendered the literal token `%s` instead of the name.

**Root cause**: two different placeholder conventions were used in the same pipeline.

* `lib/localization/art_strings.dart` declared `'welcome_to': 'Welcome to X.Art, %s.'`
  (printf style, all three languages).
* `A.f()` only replaced `{0}` style slots, so `%s` was never consumed and went
  straight to the widget tree.

Contributing factors found during the audit:

* `A.f()` did not defend against unresolved tokens, so any mismatch was invisible
  until a human read the screen.
* An empty/whitespace name had no fallback, so even `{0}` would have produced
  “Welcome to X.Art, .”.
* The chat greeting used its own inline `lang == ... ? ...` string building instead
  of the localization table — a second, divergent path.

**Fix**

1. All six greeting strings now use `{0}` (en / fa / ar).
2. `A.f()` accepts `{0}`, `{n}`, `{name}`, `%s` (sequential) and `%n$s`, then runs
   `stripPlaceholders()` so an unresolved token can never be rendered.
3. `A.safeName()` provides a localized fallback (`friend` / `دوست من` / `صديقي`)
   and clamps to 40 chars; used by the board, the “welcome home” line and the chat.
4. The chat greeting now uses `A.f('greet_hi', …)` — one code path only.
5. **Regression guard**: `tests/test_localization.py` (7 tests) fails the CI build if
   any `%s` / positional printf appears in the tables, if a formatted key has no
   slot, if a key used in Dart is missing, or if the three language tables diverge.
   This suite fails on the original bug by construction (`test_no_printf_placeholders_left`).

## Defect 2 — the screen appears washed out / white and blurred

**Symptom**: nearly the whole surface looked faded white; content was hard to read.

Three independent causes were found:

### 2a. White-on-white in the light theme (the dominant cause)
The rebuilt shell paints a light canvas, and the dense console pages
(`AccountsPage`, `ContactsPage`, `MessagingPage`, `ReportsPage`) are written with
white text/icons and no opaque background of their own (`PageScaffold` has none).
In Light mode the light shell background therefore showed *through* those pages while
their text stayed white → a screen of white-on-white that reads as “faded”.

**Fix**: `_console()` in the shell now wraps those pages in an explicit
`ColoredBox(#05070C)` plus the dark theme, so the console surface is opaque in both
themes and contrast is guaranteed.

### 2b. `BackdropFilter` on every glass card
`GlassCard` blurred with `sigma 18` by default. On a real Android device a stack of
full-width blurs over a light/white background produces the characteristic milky
haze, and costs GPU time every frame (also the cause of jank while scrolling).

**Fix**: blur is now **opt-in** (`blur = false` by default, `sigma 10` when used).
Cards keep the glass gradient + hairline border and stay crisp. The dock, sheets and
dialogs use their own bounded blur only where it is actually needed.

### 2c. Light glass tint was nearly white, plus a full-cover white flash
* `DS.glass()` in light mode used `white @0.94 → #F4F5F9 @0.85`, i.e. essentially
  white on a white page: no separation, no contrast.
  Now light mode uses opaque white → `#FAFBFD` with a `0x1F000000` hairline, and the
  page background was darkened to `#EDEFF4` so cards visibly sit on something.
* The onboarding door transition covered the frame with a **full white `ColoredBox`**
  at peak flash. Replaced with a bounded radial glow (`Opacity ≤ 0.55`, radial
  gradient) that cannot paint the screen white.

### Also fixed in the same audit (same family of bugs)
* The portrait used `ClipRect` + `ShaderMask(BlendMode.dstIn)` multiplied with an
  `Opacity` chain. If the shader or the decoded frame was late, Art became invisible
  and the stage looked empty/white. The mask is gone; the image is drawn directly with
  `gaplessPlayback` and a real fallback widget (`_ArtFallback`) so the stage is never blank.
* `ArtAvatar`/`ArtPortrait` have explicit `errorBuilder` fallbacks (an “A” monogram),
  so a missing asset can never leave an empty white circle.

**Guard**: the layer rules are now encoded in the design system — no default blur, no
full-surface white overlays, every glass surface has a border and an opaque base in
light mode — so a future screen cannot reintroduce the effect by accident.

## Defect 3 — Settings entries were partly decorative (same report)
`A.f`/state wiring aside, the new Settings screen had rows without real destinations.
All rows now navigate to a working screen or toggle a persisted setting, and the
newest additions report live data:

| Row | Real behaviour |
|---|---|
| Appearance | `app.setTheme('ios_light' / 'obsidian')`, persisted in SharedPreferences |
| Language | `app.setLang('en' / 'fa' / 'ar')`, persisted + audited, RTL applied app-wide |
| Account management | opens the real accounts page |
| Official limits | `limits_status` from SQLite per account, real wait/UNKNOWN state |
| Campaign settings | opens the real send settings (speed, caps, order) |
| AI memory | `ai_memory_get/set/clear` with key whitelist |
| AI model | `ai_model_status`: real engine, real GGUF detection, real disk numbers |
| Online provider | persisted switch, off by default, clearly marked unused |
| Notifications | `app.setNotifications`, persisted |
| Audit log | `audit_log` entries with account + timestamp |
| Clear data | clears Art memory + chat, audited, reports the real result |
| Replay intro | replays the cinematic scene |
| Terms / About / Support | real content, versioned terms, working support link |
