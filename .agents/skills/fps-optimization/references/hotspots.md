# pygame-ce hotspots on the Raspberry Pi 3B+

What is slow when Famigame draws on the Pi, how to spot it, and how to fix it without
changing the image. Costs were **measured on the Pi** (2026-12-16, pygame-ce 2.5.8,
Python 3.13, 1280×720 32-bit display surface, game stopped, no profiler). Re-measure if
the hardware or the display path changes, and add new findings here.

## The rule of thumb: count pixels, not calls

Drawing costs are roughly proportional to the **area touched**:

| Operation on the Pi | ms |
|---|---|
| `screen.fill(color)`, full screen | 3.7 |
| `blit` full screen, opaque surface after `convert()` | 4.4 |
| `blit` full screen, surface **not** converted (24-bit) | 7.0 |
| `blit` full screen, `SRCALPHA` (per-pixel alpha) | 16.2 |
| `blit` full screen, opaque surface with `set_alpha(120)` | 26.4 |
| `pygame.Surface((1280, 720), SRCALPHA)` (create only) | 3.6 |
| `transform.smoothscale` 1280×720 → 640×360 | 40.3 |
| `display.flip()` (upload to GPU, fixed) | ~12.4 |

A frame has ~12.4 ms of `flip`, so at 30 FPS only **~21 ms** remain for update and
render: about **five opaque full-screen passes**, or **one** full-screen alpha pass and
little else. Before anything else, count how many full-screen (or near full-screen)
passes the target makes per frame.

Small operations (each call):

| Operation | ms |
|---|---|
| `draw.circle` r=4 / r=30 | 0.011 / 0.025 |
| `draw.aacircle` r=30 | 0.234 |
| `draw.rect` 300×120 filled / with `border_radius=18` / outline 4 px rounded | 0.154 / 0.263 / 0.143 |
| `blit` of a pre-rendered 300×120 card | 0.132 |
| `blit` sprite 64×64 `SRCALPHA` / colorkey | 0.081 / 0.065 |
| `font.render` of 20 characters, antialiased | 0.204 |
| `blit` of already rendered text | 0.139 |
| `transform.rotate` 64×64 | 0.204 |
| `draw.line` 200 px, width 3 / `draw.polygon` 6 vertices | 0.038 / 0.062 |

Hundreds of small calls add up (700 dots = ~8 ms), but one full-screen alpha overlay
costs more than all the cards of a screen. Fix the big areas first.

## Catalogue

Each entry: **symptom** (in profile or code) → **fix** → **watch out**.

### H1. Static background redrawn every frame
- Symptom: `fill` plus a pattern (dots, stripes, grid, arena floor) drawn in `render()`
  every frame. Many `draw.circle`/`draw.line` calls with identical arguments each frame.
- Fix: render it once into a surface (`convert()`), keyed by `(w, h, scale)`. Blit it
  instead of `fill` + pattern: replaces the fill, it does not add a pass.
- Example: `LobbyRenderer._draw_background` in `src/host_ui.py`.
- Watch out: `convert()` needs a display (`pygame.display.get_surface()`), tests run
  without one. The blit already covers the screen: remove the `fill` it replaces.

### H2. Static layers rebuilt every frame (arena, board, panels, HUD frames)
- Symptom: the same rounded cards, shadows, borders, labels and decorations drawn each
  frame; only a few values (score, timer, bar) change.
- Fix: merge everything static into **one** pre-rendered layer (background + arena + card
  frames + fixed labels) and draw only the dynamic parts on top. Re-render the layer when
  its key changes (size, players and their order, round state).
- Watch out: anything that animates (pulsing, blinking, highlighted card) must stay out of
  the layer, or the layer must be keyed by the animation frame.
- Measured on the lobby (Pi 3B+, 2026-12-16): 55 `draw.rect` + 21 `blit` + 19 text renders
  (32 ms) became **one** full-screen blit of the cached scene plus the pulsing button
  (9 ms): 22.6 → 47.0 FPS. The cached full-screen copy costs ~7 ms on the Pi in the real
  KMS display path (4.4 ms in the isolated micro-benchmark), so a full-screen layer
  has a floor: `flip` (~12 ms) + ~7 ms ≈ 47 FPS.
- Keep the static/dynamic split exact: draw the dynamic part **after** the layer and
  check it does not overlap items that the original drew later (pixel compare catches it).
- Make the cache switchable (`scene_cache_enabled`) and test **cached vs uncached for
  identical pixels** over many states (sizes, player counts, times, state changes), then
  **mutation-test the key**: remove each field from it and check the tests fail.
  Equivalent mutants (a field derived from another, or never drawn) are fine; anything else
  that survives is a gap in the tests (here: resolution changes, sound label with the other
  button selected, blink times that never hit the blink window).
- Fall back to the original drawing while something animates (join, ping): no regression.
- A screen that **never animates** (game select) needs no dynamic part at all: cache the
  whole screen (key: size, content, selection, roster, blink) and blit it. Select went
  from 17.5 to 49.1 FPS on the Pi (render 44 → 8 ms). Bound the cache (4 entries of
  3.7 MB): the cursor moves, each position is a different key.
- When mutation-testing a cache key, **change each field in isolation** in the test. Fields
  that change together hide each other (changing `played_ids` through `set_games` also moves
  the cursor; editing the instructions right after moving the cursor): the first run of the
  select cache missed 3 of 12 mutations for that reason.
- Shared helpers matter: `_draw_neobrutalist_background` (`src/screens.py`) redraws 727 dots
  and a fill every frame, 15.8 ms on the Pi, for **five** screens (intro, countdown, results,
  podium, select). Cache it per `(w, h)` in the runs of the screens that still use it.
- Measured (intro, countdown, results, podium; 2026-12-20): caching only `_draw_neobrutalist_background` per size
  (blit instead of 727 circles + fill) saves ~5.5 ms, not the 15.7 ms of the drawing: the copy of a full
  screen costs ~5-7 ms on the Pi. The real gain comes from also caching the screen's static card/rows in the same
  scene (render 28-32 -> ~10 ms).
- A layer **under** moving things that must stay **above** static ones (podium confetti under the pedestals): keep the
  opaque scene (background + statics) and a second `SRCALPHA` layer with only the statics; draw the movers on the
  scene and re-blit the alpha layer only on each mover's box when it touches a static box. Anti-aliased text that spills
  out of its card leaves half-transparent pixels in that layer, and re-blitting them double-blends: check with
  `pygame.mask.from_surface(layer.subsurface(box), 254)` that the pixels under every text are opaque, else draw by hand.
- Test pitfall: `pygame.display.get_surface()` returns the **same** object each time. A test that renders "cached" and
  "uncached" into two calls of it compares the surface with itself and passes forever (the mutation test showed every
  key mutation surviving). Render into a fresh `pygame.Surface(size)` per call.

- Next step beyond this layer (needs a decision): `screen` keeps its pixels between frames,
  so repainting only the dynamic rectangle would remove the full-screen copy. It changes
  the contract between renderers (invalidate when another screen draws, on fullscreen
  toggle, on `set_mode`).

- Games with a grid (sinking floor, 144 tiles = 288 rounded rects, ~25 ms on the Pi): keep a
  layer with **all tiles in their normal state**, copy it each frame and redraw only the
  tiles that differ. Tiles that left for good are carved out of the layer once (blit the
  tile's rectangle from a layer with only background and frame); tiles that move outside
  their normal pixels (shaking, shrinking) are restored from that layer before drawing.
  Sinking floor went from 14.1 to 31.5 FPS (render 56 -> 18 ms).
- HUD cards and pills as `SRCALPHA` sprites cropped with `get_bounding_rect()`: -2.9 ms
  for 4 cards and 3 pills, pixel-identical. The same trick for **moving** entities (avatar
  + shadow + name tag keyed by size) was slower: every new size (jump, fall) builds a
  sprite, and a few primitive calls per entity are cheaper than an alpha blit plus misses.
  With a **fixed** size (tank avatars in tank_battle, keyed by colour, shape, radius and blink) the
  sprite does pay: -0.8 ms for 4 tanks. A `min`/`max`-free rewrite of the tank collision code
  saved only 0.3 ms (4 players) / 0.7 ms (8): not worth the physics risk.

- Per-pixel-alpha layers for **scattered** effects (smoke particles in firefighters: a full-screen
  `SRCALPHA` layer, ~19 ms of 43 ms render on the Pi): group the particles by overlapping
  bounding boxes (grid + union-find) and give each group a small layer. Circles in a group keep
  their order (each overwrites the previous one in the layer, then one blend), groups do not
  touch, so the pixels are identical. Render 43 -> 24 ms with ~30 particles.
- A persistent copy of the static layer that also holds the **slowly changing** cells (burnt,
  burning, wet): diff a per-cell code each frame, and for the changed cells restore the
  background and redraw every cell whose area (plus the stroke width) touches them, in the
  original order. Rebuilding sprites on each change costs ~5 ms on the Pi: keep their canvas
  small (margin 16, not 96: max frame 48 -> 41 ms).

- A layer that **moves** (arena under screen shake): a colorkey blit of the whole sprite costs as much as a
  full-screen pass (+7 ms on the Pi). Split it into opaque rectangles (centre and bands, plain blits)
  plus four small corner boxes with the colorkey, and copy the static background only where the arena
  does not cover it: bomb_dodge long-run p95 33.1 -> 28.5 ms. Verify the split with a mask at build time.
- The reference (uncached) path must not share the cache helper: in bomb_dodge the "uncached" dim
  silhouette went through the same cached sprite and hid a missing key field until the mutation test.

- Sprites for HUD and moving entities (sumo, 37 FPS): do **not** crop them with `get_bounding_rect()`
  (~10 ms per call on the Pi, a 286 ms first frame); compute the canvas margins from the drawing
  geometry and let the pixel tests catch an overflow. Blit a sprite only if it lies fully inside the
  screen: pygame clips partly off-screen primitives differently (1-2 pixels differ at the edge),
  so those are drawn by hand. A ring that shrinks one pixel every few frames is cheap to keep in
  a layer if a change of blink phase only repaints the stripes (same polygons, same last writer)
  and a change of radius restores only the old ring's bounding box from the background.

- A scrolling belt (treadmill_dash, stripes at integer pixels): one opaque strip per **distinct stripe-position tuple**
  (60 at 1280 wide, shared by all lanes, bounded) replaced ~25 primitives per lane: -1.4 ms for 4 lanes. Per-lane
  layers that were drawn card by card can only move into one scene layer if lane content never spills into the next
  lane (below scale 0.25 it does: draw by hand).
- Mutation tests: a sprite whose fill equals the colour behind it (white name tag on a white card) is invisible, so the
  test needs a cream card or an obstacle behind it; and font sizes are clamped (`max(10, ...)`), so a key field derived
  from the scale can look removable at small scales. Search the screen widths where **only that field** changes.

- A sprite of a shape drawn with **float vertices** (`draw_cute_avatar` star and drop) is not always translation
  invariant: pygame truncates `centre + offset`, and when an offset is an almost exact integer (radius 25, 50: radius
  x 1.12 = 28.000000000000004) the float rounding depends on the size of the centre coordinate, so the sprite pasted
  at x=476 differs from the shape drawn there. Detect those sizes (a vertex within 1e-9 of an integer) and draw them
  by hand. Cards whose avatar or text stick out of the card at small scales also have to be drawn by hand.
- Football (21.5 -> 38.5 FPS): the kick-zone ring was a new `SRCALPHA` surface plus `draw.circle` per player and frame; it only
  takes 3 alphas per team colour, so 6 sprites cover the whole match. A moving player (backdrop circle + avatar + name plate) as **one**
  sprite with a fixed size (keyed by team, colour, shape, name, scale, blink) pays when the order of the original drawing is kept inside
  the sprite; the canvas is the union of the drawn rectangles (no `get_bounding_rect`).
- Update savings are not always visible: in king_of_the_hill (4 players) a cheaper `update` (-1.0 ms) made `render`
  1 ms longer (the first blit waits for the previous flip's upload), so the total did not move. Judge update-side
  changes by total p50/p95, not by the `update` column.

- A thin outline is not translation invariant (fishing docks): `draw.rect` with `width=2` and `border_radius` on a 3 px high rect
  paints a huge dark rectangle whose extent depends on the position, so a sprite drawn at the origin differs from the screen. Only
  sprite shapes whose height is larger than twice the outline width. A fish drawn by hand (6 primitives, 0.2 ms) as a sprite saved only
  0.3 ms for 17 fish: alpha blits of mostly transparent canvases cost about as much as the primitives.

### H3. Full-screen translucent overlays
- Symptom: a `SRCALPHA` surface or `set_alpha` the size of the screen blitted every frame
  (pause dim, flashes, fog, vignettes, transition fades). 16–26 ms each on the Pi.
- Fix, in order of preference: (a) while the overlay is static (pause menu), compose
  "scene + overlay" **once** when it appears and blit that opaque result each frame;
  (b) restrict the overlay to the area that needs it; (c) for short flashes, accept the
  cost only during the flash.
- Watch out: (a) freezes the scene under the overlay. Fine for pause (the game is frozen
  anyway), wrong for live effects. Check pixels with `compare`.

### H4. Surfaces created every frame
- Symptom: `pygame.Surface(...)` inside `render()` or helpers called per frame,
  especially large or `SRCALPHA` ones (3.6 ms for a full-screen one, before drawing).
- Fix: allocate once (per size) and reuse: `surf.fill((0, 0, 0, 0))` to clear, or better,
  cache the finished result if it doesn't change.

### H5. Unconverted surfaces
- Symptom: surfaces created with a different depth, loaded images, or generated surfaces
  (QR code, symbols) blitted without `convert()`/`convert_alpha()`: every blit converts the
  pixel format (7.0 ms vs 4.4 ms full screen).
- Fix: `convert()` (opaque) or `convert_alpha()` (with transparency) once after creation,
  when a display exists.

### H6. Per-pixel alpha where it isn't needed
- Symptom: `SRCALPHA` sprites for opaque shapes, or alpha surfaces for things drawn on an
  opaque background.
- Fix: draw directly on the target surface, or use an opaque surface with a colorkey
  (slightly faster than per-pixel alpha). Keep `SRCALPHA` for soft edges and real
  translucency.
- Watch out: colorkey edges are hard, antialiased edges change. Check pixels.

### H7. Scaling and rotating every frame
- Symptom: `transform.scale`/`smoothscale`/`rotate`/`rotozoom` on each frame (40 ms for
  a full-screen `smoothscale`).
- Fix: cache the results by size or by angle (bucket the angle to whole degrees or steps
  if that is visually identical; otherwise cache the exact angles that occur).
- Watch out: a bucketed angle changes pixels. Keep it only if `compare` is identical or
  the user approves.

### H8. Many small primitives with the same look
- Symptom: hundreds of `draw.circle`/`draw.polygon`/`draw.line` per frame for particles,
  dots, tiles, player symbols, decorations.
- Fix: pre-render one sprite per (shape, color, size) and blit it. Static groups go into
  a layer (H2).
- Watch out: a sprite blit (0.065–0.081 ms) is not cheaper than a tiny circle (0.011 ms).
  It only pays for complex shapes (several primitives, `aacircle`, outlines) or when the
  group becomes part of a static layer.

### H9. Grids redrawn cell by cell
- Symptom: grid games (snakes, paint floor, sinking floor, firefighters, memory race)
  drawing every cell every frame even though few cells change.
- Fix: keep a persistent board surface. Redraw only the cells that changed since the last
  frame (track a set of dirty cells in `update()`), then blit the board once.
- Watch out: reset the board on `init()`/restart. Effects that cross cells (glow, smoke)
  belong in a dynamic layer on top.

### H10. Text rendered every frame
- Symptom: `font.render` for labels that rarely change (names, titles, instructions,
  scores between changes).
- Fix: cache rendered text by `(text, size, bold, color)`, bounded (clear it on state
  changes or limit its size). Static labels go into the layer (H2).
- Watch out: saves only ~0.2 ms per text on the Pi (rendering costs about the same as
  blitting the result). Worth it with many texts, or with long texts and big fonts.

### H11. Work hidden under other work
- Symptom: something drawn and then completely covered (background under a full-screen
  arena, a panel under a full-screen overlay), or drawing outside the screen.
- Fix: skip the covered drawing. Clip with `screen.set_clip` or skip off-screen entities.

### H12. Update-side costs
- Matter only when `update` p95 is significant on the Pi (rarely: sumo is 2.2 ms vs
  31 ms of render).
- Symptoms: O(n²) pair checks with many entities, per-frame list/dict/object
  allocations, repeated `math.hypot`/`sqrt` where squared distances suffice, recomputing
  constants, scanning whole grids to find a few items.
- Fixes: spatial hashing or early-out bounds, compare squared distances, precompute at
  `init()`, keep indexes of active items.
- Watch out: never change the order or the number of random draws, the physics step, or
  any rounding that affects outcomes. Tests and snapshots will catch most of this.

## What does not help (measured or reasoned)

- **Rewriting drawing code in Rust or C.** pygame's drawing functions are already C; the
  cost is in memory traffic. Only heavy *Python* logic in `update` could gain from native
  code, and that needs the user's approval (rule 6).
- **`pygame.SCALED` at 1280×720.** It measured slightly worse (16.9 vs 18.0 FPS in the
  lobby). A lower internal resolution with `SCALED` (960×540: 23.1 FPS) is a **global
  decision** for the user.
- **Caching text alone.** See H10.
- **`display.update(rects)` (dirty rectangles).** Not measured with KMS/DRM and
  `opengles2`. SDL may upload the whole surface anyway. Measure before relying on it, and
  treat it as a global change (it touches the main loop in `main.py`).
