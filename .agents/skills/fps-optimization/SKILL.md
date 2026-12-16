---
name: fps-optimization
description: >-
  Measure-first procedure to study, optimize and verify the frame rate of ONE
  Famigame target on the Raspberry Pi: a generic host screen (lobby, game select,
  intro, countdown, results, podium, pause overlay) or a single minigame. Covers
  baseline measurement with the project's bench tool (PC and Pi), profiling,
  code study against a catalogue of pygame-ce hotspots, one-change-at-a-time
  optimization with pixel-exact visual regression checks, tests, and recording
  the results in TASK-028. Use when asked to optimize FPS or performance, fix
  lag or slowness on the Raspberry Pi, profile a screen or minigame, work on
  TASK-028, or invoke /fps-optimization.
---

# FPS optimization (Famigame on Raspberry Pi)

Goal: make one **target** render faster on the Raspberry Pi 3B+ **without changing
what the player sees or how the game plays**. Every claim of improvement is backed by
a before/after measurement taken with the same command.

A **target** is one of:

| Kind | Bench name | Main code |
|---|---|---|
| Generic screen | `lobby`, `select`, `intro`, `countdown`, `results`, `podium` | `src/host_ui.py`, `src/screens.py`, `src/screen_manager.py` |
| Pause overlay | `pause:<game_id>` | `PauseDialogRenderer` in `src/screen_manager.py` |
| Minigame | `game:<game_id>` | `src/minigames/<game_id>.py` |

`python tools/perf/bench.py list` prints every valid name. Groups: `screens`, `games`, `all`.

Read before starting: [harness/tasks/TASK-028-raspberry-pi-performance.md](../../../harness/tasks/TASK-028-raspberry-pi-performance.md)
(goal, past measurements), [references/hotspots.md](references/hotspots.md) (what is
slow and how to fix it), and §7–§9 of [docs/deploy-rpi.md](../../../docs/deploy-rpi.md)
(how the Pi runs the game).

## Facts that shape every decision

- **Reference hardware:** Raspberry Pi 3B+, KMS/DRM with `SDL_RENDER_DRIVER=opengles2`,
  1280×720, Python 3.13, pygame-ce 2.5. The game asks for 60 FPS.
- **Budget per frame:** 16.7 ms for 60 FPS, 33.3 ms for 30 FPS. Use the goal agreed in
  TASK-028; while none is agreed, report against both and treat **p95 ≤ 33.3 ms on the
  Pi** as the minimum bar.
- **Presentation (`flip`) costs ~12.4 ms per frame on the Pi, whatever the target draws**
  (uploading 1280×720 to the GPU). No per-target change reduces it. Only global decisions
  do (lower internal resolution, another display path), and those need the user.
- Measured on the Pi (2026-12-16, 4 players): lobby 22.1 FPS (render 32.4 ms), sumo
  21.7 FPS (render 31.3 ms, update 2.2 ms). **Render time is almost always the problem.**
  The CPU drawing in pygame (`fill`, `blit`, `draw.*`, `font.render`) dominates.
- **Count pixels, not calls.** On the Pi one opaque full-screen pass (`fill`, `blit`)
  costs ~4 ms and one full-screen alpha blit 16–26 ms. At 30 FPS, after `flip`, ~21 ms
  remain: about five opaque full-screen passes. Costs per operation:
  [references/hotspots.md](references/hotspots.md).
- **PC numbers are not Pi numbers.** On the PC with `SDL_VIDEODRIVER=dummy`, `flip` costs
  ~0 and rendering is ~25× faster (lobby: 1.3 ms vs 32 ms). Use the PC to profile (which calls are expensive) and
  for visual snapshots. Decide and report with Pi numbers.
- pygame's drawing functions are already C. Rewriting game code in Rust/C does not help
  rendering. Fewer pixels touched per frame does.

## Hard rules

1. **Measure before and after with the identical command** (target, frames, players, seed,
   resolution, machine). No measurement → no claim.
2. **Pixel-identical output.** `bench.py compare before after` must exit 0. A visible
   difference is allowed only if the user approves it after seeing the diff images.
3. **Same gameplay.** All tests pass. Do not change rules, timings, physics, or the order
   in which the game consumes random numbers.
4. **One change at a time.** Implement → test → compare → measure → keep or revert.
   Revert changes that don't beat the noise. No speculative complexity.
5. **Stay in the target's files.** Editing a shared module (`src/host_ui.py`,
   `src/screens.py`, `src/screen_manager.py`, `src/minigames/base.py`, `collisions.py`,
   `symbols.py`, `coop.py`) is allowed only when the hotspot lives there. Then snapshot and
   measure **every** target that uses it (usually `screens` or `all`).
6. **Global decisions need the user:** internal resolution, FPS cap, display/render path,
   new dependencies (e.g. numpy), native code, removing or simplifying effects or art.
   Propose them with numbers; don't implement them.
7. **Git:** work on a branch `perf/<target-slug>`. Never commit, push or merge unless the
   user asks. Never stash, reset or discard the user's changes.
8. **The Pi:** measure only through `tools/perf/run_on_pi.sh` (it uses a separate copy,
   stops and restarts `famigame.service`). Never edit the installed game in `~/famigame`.

## Tools

```bash
# PC (from the repo root, with the project venv)
python tools/perf/bench.py list
python tools/perf/bench.py run <target> [--profile [--sort cumulative]] [--snapshot DIR] [--json FILE]
python tools/perf/bench.py compare DIR_BEFORE DIR_AFTER          # exit 0 = identical

# Raspberry Pi (same arguments; relative out/ paths are copied back to tools/perf/out/pi/)
tools/perf/run_on_pi.sh famigame@<pi-ip> run <target> --fullscreen --json out/<slug>-before.json --label antes
```

- Defaults: 600 measured frames after 60 warm-up frames (10 s of game time), 4 players,
  1280×720, seed 1234. The clock is synthetic (1/60 s per frame) and every `random.Random()`
  is seeded, so a run is **deterministic**: same frames, same pixels.
- In `game:` targets, bots press buttons and move. If the game ends, the bench restarts it
  (`reinicios` in the output). Restarts cause `max` spikes: judge with **p50/p95**.
- Output: FPS (unthrottled), and mean/p50/p95/p99/max ms for `total`, `update`, `render`
  and `flip`, plus a markdown row for TASK-028.
- Snapshots: `--snapshot DIR` saves PNGs at frames 30, 150, 330 and 630 (counting the
  warm-up; change with `--snapshot-frames`). `compare` writes diff masks to `DIR_AFTER/diff/`.
- `--profile` adds cProfile overhead (~10–15 % in the lobby on the Pi, more in Python-heavy
  code). Use it to rank costs, not for FPS numbers.
- Pi address: `docs/deploy-rpi.md` §6. Scratch output goes to `tools/perf/out/` (git-ignored).

## Procedure

Keep a ledger in `tools/perf/out/<slug>/ledger.md` (template at the end). Update it at
every step: it is the evidence for the final report.

### Phase 0 — Prepare

1. Identify the target and its bench name. Read the target's files and TASK-028.
2. `git status`: clean → `git switch -c perf/<slug>`. Dirty or on another branch → ask the user.
3. Test baseline: `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m pytest -q`.
   Record the result. Pre-existing failures are not yours; new ones are.

### Phase 1 — Baseline measurement

Run all of these **before editing any code**:

```bash
S=tools/perf/out/<slug>
python tools/perf/bench.py run <target> --snapshot $S/before                     # pixels
python tools/perf/bench.py run <target> --profile --top 30 > $S/profile-pc.txt     # PC profile
python tools/perf/bench.py run <target> --profile --sort cumulative --top 40 >> $S/profile-pc.txt
tools/perf/run_on_pi.sh <host> run <target> --fullscreen --json out/<slug>-before.json --label antes
tools/perf/run_on_pi.sh <host> run <target> --fullscreen --profile --frames 300 > $S/profile-pi.txt
```

- Run the Pi measurement **twice**. The spread between runs is the noise. Treat differences
  under ~5 % or under 1 ms as noise.
- If shared modules may be touched, also snapshot the whole set now:
  `bench.py run all --snapshot $S/before-all`.
- If the Pi is unreachable, continue on the PC, label every number "PC", and tell the user
  that the gain is unconfirmed. Never present PC gains as FPS on the Pi.

### Phase 2 — Study the code

Goal: know where every millisecond of `render` (and `update`, if it matters) goes.

1. Read the target's `render()` and `update()` completely, plus every helper they call.
2. Map the profile to code: `--sort tottime` shows which pygame calls cost the most.
   `--sort cumulative` shows which of our functions make them.
3. Build a **per-frame inventory** in the ledger: for each drawing operation, how many times
   it runs per frame, the area it covers (in full-screen equivalents for large ones), and whether its result changes between frames
   (static / changes rarely / changes every frame). Also note alpha (per-pixel or not) and
   surfaces created per frame.
4. Check each item against [references/hotspots.md](references/hotspots.md).
5. If `update` p95 is above ~3 ms on the Pi, inventory it too: loops over all entities or
   cells, O(n²) pairs, allocations per frame, repeated computations.

### Phase 3 — Plan

List hypotheses in the ledger, each with: change, files, expected saving on the Pi (ms,
from the profile), confidence, risk, and the hotspot pattern it applies.

- Order them by expected saving ÷ risk. Do the biggest safe win first.
- Mark hypotheses that need a global decision (rule 6) and keep them for the report.
- If the plan touches shared modules or more than ~150 lines, show it to the user first.

### Phase 4 — Iterate (one hypothesis per cycle)

1. Implement the smallest change that tests the hypothesis. Keep the code readable and
   follow the project's style. Comments explain *why* something is cached.
2. Run the target's tests, then the full suite.
3. `bench.py run <target> --snapshot $S/after` → `bench.py compare $S/before $S/after`.
   Not identical → inspect `$S/after/diff/`. Fix it, or revert, or (only if the change is
   intended and invisible in play) ask the user to approve the difference.
4. Measure on the PC for a quick signal, then on the Pi with the baseline command.
5. **Keep** the change if the Pi gain beats the noise. **Revert** it otherwise
   (`git restore <files>`). Log the result either way.
6. Stop iterating when the goal is met, when only global decisions remain, or after three
   consecutive hypotheses with no measurable gain.

Cache correctness checklist for every cache you add:
- The key includes **everything** that changes the output: size, scale, text, colors,
  players and their order, state flags, animation frame (bucketed).
- It is invalidated on `init()` or restart, and on resolution changes.
- It is bounded (text caches: limit the size or clear on state change). The Pi has 1 GB
  and a full 1280×720 surface takes 3.7 MB.
- `convert()`/`convert_alpha()` only when a display exists (tests run without one): see
  `LobbyRenderer._draw_background` in `src/host_ui.py`.
- A test covers it when the logic is not trivial (cache hit, invalidation).

### Phase 5 — Verify

1. Full test suite: no new failures compared with Phase 0.
2. Final `compare` against the Phase 1 snapshots: identical, or approved differences only.
   If shared modules changed, compare `all` against `before-all`.
3. Final Pi measurement with the baseline command: `--json out/<slug>-after.json --label despues`.
4. Ask the user for a short playtest on the Pi with real phones (the service is running
   again after the bench). Give a checklist: the target looks the same, no flicker or
   stale elements (wrong scores, frozen timers, missing players), inputs feel the same,
   sound still plays, and the game works with 2 and with 8 players.

### Phase 6 — Record and report

1. TASK-028: add or update the target's row in the per-target table (Spanish, like the
   rest of the harness): date, Pi FPS and p95 before → after, main changes, pending global
   proposals. Keep the file's style.
2. If the change taught something general (a new hotspot, a measured cost), add it to
   [references/hotspots.md](references/hotspots.md).
3. Report to the user: before/after table (Pi), what changed (links), what was tried and
   reverted, test and snapshot results, the playtest result, and proposals that need a
   decision. Suggest a commit message, e.g. `perf(sumo): cache static ring and HUD cards`.

## Optimizing everything (campaign)

1. Survey: `tools/perf/run_on_pi.sh <host> run all --fullscreen --json out/all-before.json`.
2. Shared code first: the generic screens and the helpers games reuse (shadow cards, HUD,
   player symbols). A gain there helps every target.
3. Then the minigames, worst p95 first.
4. One target per branch and per agent. Agents may work in parallel only on disjoint files
   with no shared-module changes. **Pi measurements are serial:** there is one Pi, and two
   benches at once corrupt each other's numbers.
5. After the campaign, re-run the survey and update TASK-028.

## Ledger template

```markdown
# Ledger: <target> (<branch>, base <sha>)

## Baseline
- Tests: <cmd> → <n passed / failures>
- Pi (`run_on_pi.sh ... <exact args>`): FPS <a>/<b> (2 runs), total p95 <x> ms,
  render <r> ms, update <u> ms, flip <f> ms
- PC: FPS <..>, render <..> ms
- Top costs (profile Pi): <call — ms/frame — where in our code>

## Inventory (per frame)
| Operation | Code | Calls | Area | Static? | Notes |

## Hypotheses
| # | Change | Files | Expected (ms) | Risk | Result |

## Iterations
### H1 <change>
- Tests: PASS | FAIL · Snapshots: IDENTICAL | DIFF (<files>) · Pi: <before> → <after> ms
- Decision: KEEP | REVERT — <why>

## Final
- Pi: FPS <before> → <after>, p95 <before> → <after> ms
- Proposals needing a decision: <...>
```
