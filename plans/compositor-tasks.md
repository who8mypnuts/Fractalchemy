# Fractalchemy Compositor — WP1–WP8 Task Breakdown

Source plan: `/home/stan/.opencode/plan/compositor-improvements-plan.md` (approved decisions D1–D8).
Status: reviewed and complete; aligned with the plan, critique, and concrete test specification.
Implementation status: WP1-1–WP1-6, WP2-1–WP2-8, WP3-1–WP3-8, WP4-1–WP4-8, WP5-1–WP5-7, WP6-1–WP6-8, WP7-1–WP7-9, WP8-1, WP8-2, WP8-3, WP8-4 and WP8-5 are complete, tested and pushed on branch `compositor` (59/59 tasks). Evidence and test results are recorded in `TASK_STATE.md`. No contract text below has been changed.
Evidence: `tzero-mcp` (`build_project_context`, `search_codebase`) plus source inspection of the current tree.

## Implementation progress

Updated as tasks ship. All listed commits are on branch `compositor`, with verification commands/results in `TASK_STATE.md`.

| Task | Status | Commit(s) |
|---|---|---|
| WP1-1 — shared compositor colour helpers | Completed | `e92f678` |
| WP1-2 — display-transform registry and settings helpers | Completed | `e92f678` |
| WP1-3 — additive scene-linear writer entry point | Completed | `e92f678` |
| WP1-4 — linear EXR and display LDR save paths | Completed | `999ba06`, `2d60695` |
| WP1-5 — persist and wire the display-transform setting | Completed | `030b88e` |
| WP1-6 — document linear save/display boundary and verify WP1 | Completed | `6e11d14` |
| WP2-1 — shared alpha helper module | Completed | `86c3fe9` |
| WP2-2 — Gaussian blur and callers on shared alpha contract | Completed | `08c3b50` |
| WP2-4 — resampling and geometry alpha-safe | Completed | `6313182` |
| WP2-3 — spatial filters and morphological operations | Completed | `dfa69ce` |
| WP2-5 — W3C-style blend and compositing equations | Completed | `8131f54` |
| WP2-6 — explicit straight-alpha Porter-Duff modes | Completed | `88e3022` |
| WP2-7 — alpha classification and coverage guard | Completed | `af97b3a` |
| WP2-8 — alpha contract docs and appearance notes | Completed | `444d485` |
| WP3-1 — domain-policy metadata for every node kind | Completed | `16646ee` |
| WP3-2 — domain-aware conversions and removal of implicit stretching | Completed | `fdf76e1` |
| WP3-3 — migrate explicit geometry processors and validate dimensions | Completed | `2bb0ba6` |
| WP3-4 — ensure generators and source/constant nodes use only the reference domain | Completed | `3535b65` |
| WP3-5 — implement combine policies and auxiliary-input resampling | Completed | `90bd000` |
| WP3-6 — make evaluator, viewers, facts, and save honour actual output dimensions | Completed | `f0728d8` |
| WP3-7 — own the structured diagnostic model and shape-failure contract | Completed | `67b6492` |
| WP3-8 — document domain policies and verify WP3 | Completed | `6c0f98c` |
| WP4-1 — decode colour parameters from sRGB display to linear at consumption | Completed | `732eff1` |
| WP4-2 — resolve Read Image paths relative to the source and surface load diagnostics | Completed | `a499dea` |
| WP4-3 — wire diagnostics through the evaluator and window UI | Completed | `94fea65` |
| WP4-4 — make Time nodes use evaluation frame + stored offset | Completed | `aeb6154` |
| WP4-5 — add the current-frame control to the window | Completed | `de2ea95` |
| WP4-6 — clear undo/redo history when the source image switches | Completed | `b8ac29d` |
| WP4-7 — update Facts/Properties UI for diagnostics, frames, and honest save wording | Completed | `d72fbca` |
| WP4-8 — document colour/frame/source changes and migration notes | Completed | `9c5d216` |
| WP5-1 — add the core snapshot evaluation job, cancellation, and result model | Completed | `36eb5f5` |
| WP5-2 — implement the bounded session cache with upstream fingerprints | Completed | `86c3fd9` |
| WP5-3 — parameter-aware lazy Switch evaluation and validation | Completed | `6d0fb22` |
| WP5-4 — add GraphNode.muted bypass semantics and persistence | Completed | `0806447` |
| WP5-5 — run evaluation on a window-owned Qt worker with generation tokens | Completed | `dbdad00` |
| WP5-6 — wire session cache lifecycle and invalidation into the window | Completed | `144ab77` |
| WP5-7 — document asynchronous evaluation, caching, lazy Switch, and mute | Completed | `6c76eec` |
| WP6-1 — finalise graph schema v3 with optional metadata and split strict/tolerant readers | Completed | `c11b79f` |
| WP6-2 — embed machine-readable graph JSON in PNG, EXR and SVG and read it back | Completed | `d983bd1` |
| WP6-3 — implement `.fcomp.json` graph export/import with validation and UI actions | Completed | `aa0705d` |
| WP6-4 — implement the effect fragment structure and core extract/apply operations | Completed | `e59dfe1` |
| WP6-5 — add built-in effects package data and loader | Completed | `3a32c90` |
| WP6-6 — add apply-effect and import-effect UI actions (no save selection yet) | Completed | `5245b92` |
| WP6-7 — recover an embedded graph from a saved image through the UI/API | Completed | `226e66f` |
| WP6-8 — document schema v3, metadata matrix, export/import/effects and TASK_STATE (WP6) | Completed | `a4843cd` |
| WP7-1 — shared display-transform selector wired to viewer/LDR export | Completed | `18d9bcc` |
| WP7-2 — dedicated inspect viewer widget (fit/100%, pan, channels, checker, A/B, cache) | Completed | `79a3099` |
| WP7-3 — inspect pixel readout with linear/display values and luma | Completed | `0dcd252` |
| WP7-4 — inspect viewer integrated into the window without a second evaluation | Completed | `337d849` |
| WP7-5 — canvas multi-selection with one-step batch drag and delete | Completed | `d0bb287` |
| WP7-6 — mute/bypass UI, shortcut/context action, and visual state | Completed | `0f6ca01` |
| WP7-7 — copy/paste of selected nodes with internal links | Completed | `c9209af` |
| WP7-8 — Save Selection as Effect using multi-selection | Completed | `25eb9e1` |
| WP7-9 — document the inspect viewer, display transform and editor conveniences (WP7) | Completed | `346aae3` |
| WP8-1 — consolidate verification fixtures and the no-thread/no-timer guard | Completed | `81bc43e` |
| WP8-2 — final README and docs/compositor.md consistency pass | Completed | `5dcfe6f` |
| WP8-3 — Write migration/appearance notes and consolidate the pinned-test update ledger | Completed | `79d8507` |
| WP8-4 — Update `TASK_STATE.md` and mark the original plan historical | Completed | `3694c36` |
| WP8-5 — Final exit-criteria, code-quality, and regression audit | Completed | `ade89b4` |

Code anchors used below:
- Core: `fractalchemy/compositor/{evaluate,nodes,graph,document,io,images}.py`; `fractalchemy/config.py` (`COMPOSITOR_EVAL_MS`).
- Shared writer: `fractalchemy/render/{output,exr,png_tiff}.py`; renderer callers in `render/final_service.py`, `animation/render_job.py`, `fragments/gl/final.py`, `ui/three_d/render_window.py`, `ui/fragments/file_actions.py`.
- UI: `fractalchemy/ui/compositor/{window,canvas,panel,save_dialog,nodes,add_menu}.py`; `fractalchemy/ui/background.py` (existing `BackgroundTask`/`QThreadPool` pattern); `fractalchemy/ui/compositor/window.py` test hook `_evaluate_now` in `tests/test_compositor_window.py`.
- Tests: `tests/test_compositor.py` (28 tests), `tests/test_compositor_typed.py` (27 tests), `tests/test_compositor_window.py` (60 tests, 1069 lines), writer tests in `tests/test_final_render.py` and `tests/test_render*.py`.
- Docs: `docs/compositor.md`, `README.md`, `TASK_STATE.md`.

Each task is one reviewable commit/PR unless stated. “Test targets” are behavioural descriptions, not test code. Documentation is updated at the end of each WP, with a final pass in WP8.

## Ordering and parallelisation

Critical path: **WP1 → WP2 → WP3 → WP4 → WP5 → WP6 → WP7 → WP8**. WP1–WP4 are the correctness gate and must not be bypassed by graph/reuse features. WP5 and WP6 may swap after WP4; WP7 depends on WP5 raw-result plumbing (no second evaluation) and WP6 effect-fragment core for apply/import actions; save-selection-as-effect lands only in WP7 after multi-selection.

Within-WP parallel opportunities:
- **WP1:** `1.1`/`1.2`/`1.3` are independent; `1.4` depends on all three; `1.5` depends on `1.2` and `1.4`.
- **WP2:** `2.1` (alpha helpers) is independent of WP1; `2.2` and `2.4` depend on `2.1`; `2.3` depends on `2.1`, `2.2` and `2.4` (it calls the shared sampling/shift helpers); `2.5` depends on `2.1`; `2.6` depends on `2.5`; `2.7` runs last. See the ownership matrix in WP2.
- **WP3:** `3.1` (domain metadata) can start once it touches only node specs; `3.2` depends on `3.1` and WP2 helpers; `3.4`/`3.5` can proceed in parallel after `3.2`; `3.7` owns the diagnostic type used by later WPs.
- **WP4:** `4.2`/`4.3` (Read Image + diagnostics) can proceed alongside `4.1` (colour); `4.4`/`4.5` (Time + frame) are independent of colour and Read Image; `4.6` (source-switch undo) is independent.
- **WP5:** `5.1` (job API) → `5.2` (cache), `5.3` (lazy switch), `5.4` (mute) can proceed in parallel after `5.1`; `5.5` (Qt worker) depends on `5.1`–`5.3`; `5.6` depends on `5.2` and `5.5`.
- **WP6:** `6.1` (schema v3) before `6.2`/`6.3`; `6.4` (effect core) is independent of export/import; `6.5`/`6.6` depend on `6.4`; `6.7` depends on `6.2`.
- **WP7:** `7.1` (display transform selector) can lead; `7.2`–`7.4` (inspect viewer) are independent of `7.5`–`7.7` (editor conveniences); `7.8` depends on `WP6-4`/`WP6-6` and `7.5`.
- **WP8:** verification tasks start incrementally (the thread/timer guard is introduced with `WP5-5` and consolidated in `8.1`), final audit last.

## Resolved contracts from critique (authoritative for tasks)

1. **Colour ownership:** `WP1-1` owns all compositor transfer functions and `decode_colour_param` in `fractalchemy/compositor/colour.py`. `WP4-1` only wires consumers to that helper. `_color_space` is an explicit user-requested image transfer using the same functions; it must not double-decode colour params.
2. **EXR depth:** the global `SaveOptions` defaults and renderer `save_image` behavior stay unchanged. `save_linear_image` treats `options.depth == 16` as half and any other value (including 32 and an accidental 8) as float32. The **compositor save dialog** changes its EXR default to 32 while preserving explicit 16; the renderer dialog is untouched.
3. **Alpha helper:** straight linear float32 RGBA; `premultiply` multiplies RGB by alpha, leaves alpha; `unpremultiply` divides only where alpha is finite and `> 1e-8`, otherwise RGB=0, alpha unchanged. Alpha is clamped only at display/save edges. `run_premultiplied` may accept shape-changing operations and returns straight RGBA. Morphology is premultiplied RGBA then unpremultiplied.
4. **Diagnostics:** `WP3-7` creates one Qt-free diagnostic model (severity, node id, kind/title, message, detail, fatal) and `EvaluationError`. `WP4-2`, `WP4-3`, `WP5-1`, `WP5-4` extend/transport that model, never redefine it. `evaluate`/`evaluate_all` remain strict (raise `EvaluationError`) for legacy callers; the job API isolates per-node failures into diagnostics with default outputs so other viewers can render. `validate()` problems remain a separate list displayed alongside diagnostics.
5. **Evaluator:** memoisation is per node (`node_id -> output dict`), not per socket. Cancellation checks occur before each node and before input pulls. Switch/switch_data use parameter-aware required inputs: only the selected socket is statically required and pulled; selecting a missing socket yields default output + diagnostic instead of falling through to another branch. Unselected sockets may be unwired without validation errors.
6. **Async seam/teardown:** `WP5-5` owns a deterministic `wait_for_evaluation()`/`evaluate_sync()` seam and updates every existing `_evaluate_now` user. Cleanup stops timer, cancels generation, waits for the window-owned worker pool/thread and is idempotent; it runs before the parented-hide branch in `closeEvent` and on `hideEvent`. The no-thread/no-timer guard lands with WP5-5.
7. **Schema v3:** on-disk node key remains `"title"`; dataclass field stays `title_override`; `"title_override"` is accepted as a read alias. Top-level graph `title` is API-only (no UI in this plan). `from_dict` stays tolerant for storage/undo/presets; `parse_graph_strict`/`import_graph`/effect/embedded readers reject malformed structure with `ValueError` and no partial mutation.
8. **Embedded graph matrix:** PNG `tEXt` keyword `fractalchemy_graph` with ASCII-escaped JSON; EXR attribute `fractalchemy:graph`; SVG second marked comment `<!--fractalchemy_graph\n...\n-->` (ASCII JSON). TIFF/JPEG/WebP/AVIF/HEIF/JXL/BMP are recipe-only and return no embedded graph. Existing recipe readers remain unchanged. `SaveOptions.graph_json` is optional and forwarded by both save paths.
9. **A/B inspect semantics:** A = loaded source Input image, B = active evaluated Output; each fit independently and displayed with the selected transform. Luma = display-encoded Rec.709 luma. Nearest-pixel mapping; readout shows linear raw and display values. Display QImages cached by `(raw identity, transform id)`.
10. **Effects UI:** `WP6-6` adds apply/import/built-ins only. `WP7-8` adds Save Selection as Effect once multi-selection exists; there is no throwaway single-selection UI.
11. **Draft proxy deferred:** no proxy scale evaluation or pixel-unit parameter metadata is in this plan. Every save is full resolution from the evaluated raw composite.
12. **Draft/time facts and pinned tests:** Time's current default is 1; no existing compositor test covers Time. Pinned tests to update deliberately are listed in `WP8-3` and owned by the task named there.
13. **Packaging:** no top-level package manifest exists; built-in effect JSON is loaded relative to the Python module/`importlib.resources`. Offscreen setup already exists in `tests/conftest.py`; WP8 verifies it rather than inventing a duplicate.

## Feasibility notes (updated after critique)

1. **WP3 blast radius:** `to_image`/`to_mask`/`to_scalar`/`to_vector` currently call `_fit_shape`/`_fit_channels` against `EvalContext` everywhere; migration touches nearly every processor. `3.2` adds an explicit target policy and `3.3`–`3.5` carry the migration checklist; split `3.3` by family if review size demands it.
2. **Cancellation:** NumPy/SciPy calls are not interruptible mid-call. Cooperative checks happen before nodes/input pulls; generation tokens discard stale results. This is sufficient for UI safety, not instantaneous abort.
3. **Existing sync window tests:** `_evaluate_now` in `tests/test_compositor_window.py` stops `_timer` and calls `_evaluate` synchronously. `WP5-5` replaces this with the deterministic wait seam and updates all callers; tests must not sleep.
4. **Metadata formats:** PNG `tEXt` is Latin-1; graph JSON is ASCII-escaped and fits keyword/field constraints. Single-field formats stay recipe-only. SVG gets a second marked comment with reader support.
5. **Built-ins packaging:** no manifest exists; module-relative JSON is the low-risk choice and a loader test covers source execution. Add packaging metadata only if a manifest is introduced later.
6. **A/B semantics:** resolved above (source Input vs active Output, fit independently, no evaluation).
7. **Effects/UI ordering:** resolved by deferring Save Selection as Effect UI to `WP7-8`; `WP6-4` core already accepts any node-id set.
8. **No benchmark harness:** deterministic call-count/cache-reuse tests are the performance evidence; no wall-clock thresholds.
9. **Plan location:** the original plan is outside the repo; `WP8-4` mirrors historical status in `TASK_STATE.md`.
10. **Pinned tests:** see `WP8-3`; no existing test covers Time defaults. `fit_shape` uses bilinear (`order=1`) zoom plus top-left crop/pad, not nearest.

---

## WP1 — Scene-linear save and display-transform boundary

### WP1-1 — Create the shared compositor colour helpers
- **WP/deps:** WP1; none. Files: new `fractalchemy/compositor/colour.py`; `fractalchemy/compositor/evaluate.py` (`linear_to_srgb`, `to_display_uint16`, `to_display_rgba8`); `fractalchemy/compositor/nodes.py` (`_linear_to_srgb`, `_srgb_to_linear`, `_color_space`); `fractalchemy/compositor/__init__.py`.
- **Change:** Create the single Qt-free owner of sRGB↔linear transfer functions and `decode_colour_param(value, fallback=...)`. Implement the standard piecewise sRGB EOTF/OETF in float32 with documented clipping policy (display conversion clips to 0..1; colour-param decode accepts display 0..1 and leaves alpha untouched). Re-export `linear_to_srgb`/`to_display_uint16`/`to_display_rgba8` from `evaluate.py` so existing imports/tests keep working. Have `nodes.py` import the shared functions and delete its duplicate definitions; migrate `_color_space` to call them as an explicit user-requested image conversion (same formulas, labels/defaults unchanged, never applied to colour params). Keep `render/exr.py:srgb_to_linear` untouched for renderer compatibility. `WP4-1` only wires colour-parameter consumers to `decode_colour_param`; it must not redefine the transfer function.
- **Acceptance:** Existing display-conversion tests (`test_display_conversion_uses_the_srgb_curve`) pass unchanged; `0`/`1` endpoints exact; `#808080` decodes to about 0.21586 linear; no duplicate sRGB formulas remain in `nodes.py`/`evaluate.py`; `_color_space` still converts an image exactly once and colour-parameter decoding is not applied twice to it.
- **Compatibility:** Public names `evaluate.linear_to_srgb`, `evaluate.to_display_uint16`, `evaluate.to_display_rgba8` remain available. Renderer output unchanged.
- **Test targets:** numeric transfer-function endpoints and midpoint; round-trip tolerance; `to_display_uint16` clips HDR/negative values to display range; `decode_colour_param` alpha preservation; `_color_space` image conversion distinct from colour-param input; existing compositor conversion test.
- **Risk:** float32 precision differences; use float32 outputs matching current `to_display_rgba8` rounding so viewer snapshots stay stable.

### WP1-2 — Add the display-transform registry and settings helpers
- **WP/deps:** WP1; `WP1-1`. Files: `fractalchemy/compositor/colour.py`; `fractalchemy/compositor/__init__.py`; `fractalchemy/compositor/io.py` (new read/save settings helpers); `fractalchemy/config.py` (constants if needed).
- **Change:** Define a small registry (ordered ids/labels, default `"srgb"` labelled “Standard sRGB”) mapping a transform id to a callable linear RGBA→display RGBA/uint16. Provide `display_transform_ids()`, `display_transform_label(id)`, `apply_display_transform(image, transform_id="srgb")` and `to_display_uint16(image, transform_id="srgb")`. Initial registry contains only sRGB and matches today’s look; unknown ids fall back to default with a test. Add QSettings helpers `load_display_transform(settings)` / `save_display_transform(settings, id)` using a new additive key `compositor/display_transform` (default `srgb`). Registry stays Qt-free; `io.py` only depends on QSettings as today.
- **Acceptance:** Registry returns sRGB as default; applying default matches existing `to_display_uint16` bit-for-bit; unknown setting falls back; setting persists and round-trips using the existing test QSettings pattern.
- **Compatibility:** No existing QSettings key changes; absent key means `srgb`.
- **Test targets:** registry default/labels; unknown-id fallback; settings round-trip in `tests/test_compositor.py` with `qapp`,`tmp_path`; `to_display_uint16` equals old path for representative HDR/alpha arrays.
- **Risk:** Future filmic/AgX transforms are out of scope; keep the registry extensible without exposing unfinished entries.

### WP1-3 — Add an additive scene-linear writer entry point in `render/output.py`
- **WP/deps:** WP1; none (can parallel `WP1-1`/`WP1-2`). Files: `fractalchemy/render/output.py` (`save_image`, `_write_exr_image`, `SaveOptions`); possibly `fractalchemy/render/exr.py` only if an attribute/API gap is found; `fractalchemy/render/__init__.py` if exports exist.
- **Change:** Add a new public function `save_linear_image(image, path, fmt, options)` that accepts a float32/float64 straight-alpha linear RGBA array directly. For EXR, write channels without any uint16 quantisation or sRGB decode: preserve values outside 0..1 and float precision. Depth mapping is explicit: `options.depth == 16` writes half; every other value (including 32, the new compositor default, and accidental/default 8) writes float32. Premultiply RGB by alpha when `options.transparent and fmt.alpha`; write the existing metadata attributes (writer/version, linear colourspace text `linear Rec.709 / sRGB primaries; scene-linear float values`, alpha associated/none) plus `options.parameters`/`options.parameters_key`, `options.attributes`, and optional `options.graph_json` under the agreed graph key. Refactor the shared EXR channel/attribute assembly so `_write_exr_image` (display-referred path) and the new linear path reuse it while keeping `save_image` behaviour byte-for-byte identical (including its `depth <= 16` half rule). For non-EXR formats, raise a clear `ValueError` directing callers to the display-referred path. Keep `save_image` signature, global `SaveOptions` defaults, and renderer callers unchanged; `SaveOptions.graph_json: str = ""` is additive.
- **Acceptance:** A float array with values >1.0 and fractional precision round-trips through EXR write/read with values preserved (within float32/half tolerance as selected); transparent EXR is associated/premultiplied and reloads/unpremultiplies correctly via `compositor.images._load_exr`; renderer `save_image` tests and all existing format writers pass unchanged.
- **Compatibility:** Additive API only; renderer path unchanged; `SaveOptions` defaults unchanged (add any new fields with defaults if needed).
- **Test targets:** EXR HDR >1 and precision round-trip using `read_exr`/`load_image` for depth 16 and 32 and for depth 8/None mapping to float32; alpha premultiplied on disk and unpremultiplied on reload; opaque EXR has no A channel; metadata recipe/linear colorspace/alpha attributes present; existing `test_exr_is_linear_premultiplied_and_carries_metadata` and `test_every_available_format_writes_and_png16_is_exact` pass unchanged; `SaveOptions()` defaults unchanged; non-EXR call raises clear error.
- **Risk:** `write_exr` accepts string attributes; preserve 16-bit/32-bit depth semantics and do not accidentally premultiply twice. Linear colourspace attribute text must differ from the display-referred writer’s “display values linearised…” wording.

### WP1-4 — Route compositor saves through linear EXR and display LDR paths
- **WP/deps:** WP1; `WP1-1`, `WP1-2`, `WP1-3`. Files: `fractalchemy/ui/compositor/save_dialog.py` (`save_composite`, `CompositorSaveDialog.options`); `fractalchemy/ui/compositor/window.py` (`CompositorWindow._write`, `_show_facts`, `_default_save_path`); `fractalchemy/ui/compositor/panel.py` (`FactsPanel.set_composite` text).
- **Change:** Change `save_composite(composite, path, fmt, options, recipe_text, display_transform="srgb")` to receive the raw linear straight-alpha float composite (from `CompositorWindow.composite`, already the raw evaluated array in `_composites`) and the selected display transform. For EXR: enrich `SaveOptions` metadata with recipe/attributes and call `save_linear_image`, never through `to_display_uint16`. In `CompositorSaveDialog`, when EXR is selected choose depth 32 by default for new saves while preserving an explicit user 16 choice; do not change the renderer save dialog. For LDR formats: call `to_display_uint16(composite, display_transform)` then existing `save_image` with recipe/parameters as today. Update facts text that currently claims everything is “saved as display-referred 16-bit” to describe EXR scene-linear vs display-referred LDR honestly. Keep `save_composite` back-compatible with a default display transform. `_write` may pass the sixth argument; update the existing 5-argument monkeypatch test (`tests/test_compositor_window.py:602-603`) deliberately in this commit.
- **Acceptance:** Saving an HDR composite to EXR from the window preserves >1 values and alpha; saving PNG/JPEG/TIFF produces display-referred uint16 with recipe metadata and selected transform; `test_saving_writes_png_and_exr_with_the_recipe` updated only where output semantics changed (EXR linear metadata/depth); saving still surfaces OSError/ValueError via the existing warning dialog.
- **Compatibility:** Existing call sites/tests passing 5 positional args still work; default transform sRGB reproduces current LDR output; EXR appearance intentionally changes to correct scene-linear values.
- **Test targets:** window save to `.exr` contains HDR values and recipe and default options depth 32; explicit half choice writes half; window save to `.png` is display-referred with recipe; LDR output unchanged between old/new display path for sRGB; facts text no longer misleading; custom display transform argument changes LDR conversion via registry test hook; 5-arg monkeypatch updated; renderer dialog default unchanged.
- **Risk:** `save_dialog.options()` currently defaults depth from the combo (`FLOAT_DEPTH_LABELS` selects index 0 = 16); change only the compositor dialog default and test both. Preserve `SaveOptions()` global defaults.

### WP1-5 — Persist and wire the display-transform setting
- **WP/deps:** WP1; `WP1-2`, `WP1-4`. Files: `fractalchemy/compositor/io.py`; `fractalchemy/ui/compositor/window.py` (`_load_settings`, `save_state`, `_write`, `_show_facts`); `fractalchemy/config.py` (key constant if pattern requires).
- **Change:** Load display transform from QSettings on window construction (fall back to `srgb`), store it on the window, and route **both** canvas preview conversion (`to_display_rgba8`) and LDR `save_composite` through the registry transform. Add a helper that re-renders raw `_composites`/source previews when the transform changes without re-evaluating. Persist on `save_state`. Unknown/corrupt values fall back silently. No new UI selector in this task (that is `7.1`), but expose getter/setter for tests and later binding.
- **Acceptance:** Setting key written by `save_display_transform` is read by a new window; changing persisted value changes both LDR save and preview conversion; absent key defaults to sRGB; close/save_state round-trips.
- **Compatibility:** Additive key; existing QSettings fixtures unaffected.
- **Test targets:** window loads default sRGB with empty settings; persisted custom transform id affects `_write` and displayed QImage consistently; malformed value falls back; geometry/graph persistence tests still pass.
- **Risk:** Qt settings tests may share keys; keep key namespaced under `compositor/` and consistent with `io.py` constants.

### WP1-6 — Document linear save/display boundary and verify WP1
- **WP/deps:** WP1; `WP1-1`–`WP1-5`. Files: `docs/compositor.md` (save/output section; facts description); `TASK_STATE.md` (WP1 log entry).
- **Change:** Document that compositor EXR writes scene-linear float data with associated alpha and preserves HDR, the compositor EXR dialog defaults to 32-bit float with explicit 16-bit half choice, LDR formats use the display-transform registry (initial Standard sRGB) for both preview and save, the recipe remains embedded, and renderer output is unchanged. Record the additive `save_linear_image` entry point and settings key `compositor/display_transform`. Run WP1 targets/exit checks and note any test/fixture updates.
- **Acceptance:** Docs match implemented controls/keys/format behaviour; WP1 exit criteria verified by automated tests listed above; README/docs links consistent.
- **Test targets:** documentation review; tag/verification run for WP1 regression tests.
- **Risk:** Keep later WP docs tasks from duplicating conflicting text; reference the evolving display-transform registry.

---

## WP2 — Alpha-correct filters, geometry, and compositing

Shared contract: `Value` images remain linear straight-alpha float32 RGBA. All spatial/resampling/premultiplied-compositing operations convert through one helper module; no processor performs ad-hoc RGB×A maths. Hidden RGB under `alpha == 0` must not bleed into neighbours. Pointwise grading and opaque results stay numerically unchanged.

**Ownership matrix (no function belongs to two tasks):**
- `WP2-1`: new `alpha.py` primitives and formulas only.
- `WP2-2`: Gaussian blur family (`_blur_image`, `_blur`, `_glow`/`_fog_glow`, `_streaks`, `_high_pass`, `_low_pass`, `_sharpen`, `_diffusion`).
- `WP2-4`: shared sampling/shift helpers and all interpolation/coordinate geometry (`_sample`, `_shift`, transforms, corner pin, distortion, shears, mirrors, tiles, border, resize scalar helper).
- `WP2-3`: non-Gaussian spatial filters and morphology (`_box_blur`, `_median`, `_bilateral`, `_defocus`, average-shift motion/zoom/radial, denoise, pixelate, erode/dilate/open/close); it calls `WP2-4` helpers and does not define them.
- `WP2-5`: all blend/composite maths including `_over`.
- `WP2-6`: the six declared `porter_duff` modes only, delegating shared composition to `WP2-5`/`WP2-1` helpers.
- `WP2-7`: classification metadata/coverage test only.

### WP2-1 — Create the shared alpha helper module
- **WP/deps:** WP2; none (independent of WP1). Files: new `fractalchemy/compositor/alpha.py`; exports in `fractalchemy/compositor/__init__.py`.
- **Change:** Implement Qt-free float32 helpers with pinned constants: `ALPHA_EPSILON = 1e-8`; `premultiply(image)` returns RGB×alpha with alpha unchanged; `unpremultiply(image)` divides RGB only where alpha is finite and `> 1e-8`, otherwise returns RGB=0, leaving alpha unchanged and never clamping alpha here; `safe_alpha(alpha)` returns that validity mask; `run_premultiplied(image, operation, *, include_alpha=True)` premultiplies, calls `operation` on an `(H,W,4)` premultiplied RGBA array (the callback may change height/width), then safely unpremultiplies. When `include_alpha=False`, alpha must pass through bit-identically and RGB is treated as unassociated with alpha excluded from filtering. Document that negative/NaN alpha is unsafe and that display/save edges clamp alpha.
- **Acceptance:** Unit tests cover zero/negative/NaN/tiny (`<1e-8` and just above) alpha, opaque bit-identity, hidden bright RGB zeroed under unsafe alpha, HDR RGB preserved, alpha bit-identical when `include_alpha=False`, shape-changing callback, no warnings/NaNs.
- **Compatibility:** New module; no processor changes yet.
- **Test targets:** explicit edge matrix for epsilon/negative/NaN/Inf; roundtrip; HDR; opaque; include_alpha=False bit identity; resize callback shape change; dtype/shape float32.
- **Risk:** Ensure alpha stays straight in returned `Value`; future nodes must not call helpers in the wrong order.

### WP2-2 — Move Gaussian blur and its callers onto the shared alpha contract
- **WP/deps:** WP2; `WP2-1`. Files: `fractalchemy/compositor/nodes.py` (`_blur_image`, `_blur_plane`, `_blur`, `_glow`/`_fog_glow`, `_streaks`, `_high_pass`, `_low_pass`, `_sharpen`, `_diffusion`); `alpha.py` Gaussian helper additions only.
- **Change:** Replace `_blur_image` internals with the shared premultiplied Gaussian helper including alpha in the spatial filter and safe unpremultiply. Keep `_blur_plane` for single-plane mask blur (2-D) and ensure masks do not go through RGB alpha code. Fold `_bright_pass` into an explicit premultiplied intermediate or corrected straight-alpha bright-pass + premultiplied blur + unpremultiply before adding to image, so glow/streaks do not double-apply alpha or fringe. Do not touch `_defocus`/`_bilateral` here (owned by `WP2-3`). Preserve opaque results and existing Gaussian result within tolerance.
- **Acceptance:** Existing `test_blur_spreads_and_preserves_alpha` passes (update only if tolerance/contract clarified); blur/glow/diffusion of a transparent bright-RGB image produces no dark fringe/colour bleed; `_high_pass`/`_low_pass`/`_sharpen` keep opaque numerical results.
- **Compatibility:** Intentional appearance correction for non-opaque inputs with hidden RGB; document in WP2 docs. Opaque outputs unchanged.
- **Test targets:** synthetic transparent-bright-pixel blur assertion (RGB under zero alpha ignored; constant red opaque/transparent edge has no dark halo); opaque Gaussian matches prior numerical reference within tight tolerance; glow/streaks no alpha bleed; low/high pass opaque values; mask blur unaffected.
- **Risk:** `_bright_pass` feeds `glow` and `streaks`; verify both output alpha and additive halo brightness stay sensible; existing tests may pin old fringe values and must be updated with documented reason.

### WP2-3 — Migrate spatial filters and morphological operations
- **WP/deps:** WP2; `WP2-1`, `WP2-2`, `WP2-4` (shared sample/shift helpers must exist first). Files: `fractalchemy/compositor/nodes.py` processors `_box_blur`, `_median`, `_bilateral`, `_defocus`, `_motion_blur`/directional_blur via `_average_shifts`, `_zoom_blur`, `_radial_blur`, `_erode`/`_dilate`/`_open`/`_close` via `_morph_alpha`, `_denoise`, `_pixelate` only; calls `WP2-4`'s `shift_premultiplied`/sampling helpers without redefining them.
- **Change:** Route all spatial neighbourhood filters through premultiplied helpers so RGB and alpha are filtered together and straight RGBA is returned. **Morphology contract is pinned:** erode/dilate/open/close operate on all four premultiplied RGBA channels and then safely unpremultiply (not alpha-only); RGB under opaque/partial pixels changes intentionally where the structuring element clips colour. Replace per-channel loops for pixelate/denoise with alpha-safe premultiplied resize/filter operations. Keep box/median/bilateral kernel style consistent; ensure `_bilateral` distance uses premultiplied/straight consistently and hidden RGB contributes nothing. Use the `WP2-4` helpers for average shifts; do not modify `_shift`/`_inverse_transform` definitions here.
- **Acceptance:** For every listed filter, a synthetic image with transparent bright hidden RGB produces no colour bleed; alpha output is filtered as intended (e.g., median/morphology changes alpha); opaque paths match previous results within tolerance except documented morphological colour change; size/radius 0 paths unchanged.
- **Compatibility:** Alpha-correctness and premultiplied morphology are intentional appearance changes; document affected node kinds and morphology colour semantics.
- **Test targets:** parameterised filter-fringe tests (hidden RGB zero-alpha next to opaque pixel); opaque regression comparisons for box/median/bilateral/denoise; premultiplied RGBA morphology refs for erode/dilate/open/close incl. semi-transparent colour; zero-size no-op; motion/zoom/radial average-shift no dark fringe.
- **Risk:** `_morph_alpha` currently alters alpha only; the pinned RGBA morphology contract changes some edge colours/tests and must be documented and tested; no further contract choice remains.

### WP2-4 — Make resampling and geometry alpha-safe
- **WP/deps:** WP2; `WP2-1`. Files: `fractalchemy/compositor/nodes.py` (`_sample`, `_shift`, `_inverse_transform`, `_transform`, `_corner_pin`, `_mirror`, `_rotate90`, `_offset_wrap`, `_tile`, `_border_extend`, `_shear`, `_polar`, `_kaleidoscope`, `_twirl`, `_ripple`, `_displace`, `_stmap`, `_lens_distortion`).
- **Change:** Add the shared `sample_premultiplied(image, sx, sy, order)` and `shift_premultiplied` helpers in `alpha.py` that interpolate premultiplied RGBA (constant-0 out of bounds for translations, shared coordinate conventions for edge modes) and safely unpremultiply. Route every processor using `_sample`/`_shift` or coordinate transforms through them; keep `_sample` available for non-image planes (displacement maps/masks) with an explicit plane API. Lossless flips/rolls (`mirror`, `rotate90`, wrap mode of `offset_wrap`, tile replication) may stay per-channel since no interpolation occurs but must preserve straight RGBA and hidden RGB; `border_extend` “Edge”/“Mirror” modes must extend premultiplied colour safely without bleeding hidden RGB. This task owns these helpers; `WP2-3` consumes them.
- **Acceptance:** Resampling/bilinear/bicubic/transform/rotate/shear with transparent bright RGB source produces no dark fringes and interpolates straight colour correctly; out-of-frame edges are transparent with RGB 0; opaque images numerically unchanged; geometry dimensions unchanged at this WP (WP3 owns domain changes).
- **Compatibility:** Intentional alpha correction; opaque results unchanged within tolerance. Do not change output dimensions in this task.
- **Test targets:** half-pixel shift/bilinear/twirl/displace/stmap/corner-pin/tile/mirror/rotate90 alpha-fringe tests; identity transform exact/near-exact; plane sampling for masks unchanged; `_resized`/`_fit_shape` plane tests.
- **Risk:** Coordinate arrays for polar/kaleidoscope cost; avoid converting many times. Ensure `_sample` callers on 2-D arrays still work.

### WP2-5 — Correct blend and compositing equations to premultiplied W3C-style maths
- **WP/deps:** WP2; `WP2-1`. Owns `_over` and blend maths. Files: `fractalchemy/compositor/nodes.py` (`_blend_rgb`, `_over`, `_mix_images`, `_mix`/`merge`, `_alpha_over`, `_alpha_under`, `_key_mix`, `_z_combine`, `_dissolve`, `_difference`, `_light_wrap`, `_drop_shadow`, `_stroke`, `_texture_overlay`, `_premultiplied_merge`, `_premultiply`/`_unpremultiply` node processors).
- **Change:** Implement blend/composite in premultiplied space: blend function B(Cb, Cs) applied to un-premultiplied colours, source-over compositing formula `co = as*(1-ab)*Cs + as*ab*B(Cb,Cs) + (1-as)*ab*Cb`, `ao = as + ab*(1-as)`, return straight RGB by safe unpremultiply. Factor/mask weight scales source alpha; keep existing blend mode names (`BLEND_MODES`, including over/add/subtract/multiply/screen/overlay/soft light/hard light/difference/exclusion/min/max/divide/colour dodge/burn) and define their straight reference formulas in premultiplied pipeline. Audit `_over` (already premultiplied formula but document/reuse), `_premultiplied_merge` semantics, drop shadow/stroke ordering, key mix. Pointwise `_premultiply`/`_unpremultiply` nodes should use shared helpers (preserving explicit node semantics, including alpha=0 safety).
- **Acceptance:** For synthetic straight-alpha inputs, every blend mode matches a straight-alpha reference W3C formula in unit tests; opaque inputs produce the same RGB as old implementation for modes where old formulas were correct; transparent background with hidden RGB does not bleed; factor/mask semantics verified.
- **Compatibility:** Intentional appearance change for semi-transparent compositing; opaque outputs unchanged; document.
- **Test targets:** reference-formula table test for all blend modes at several alpha pairs; mix with mask/factor; alpha_over/under; drop shadow/stroke fringe; premultiply/unpremultiply node round-trip; opaque regression for `_mix` and `_over`.
- **Risk:** Some modes (divide/colour burn/dodge) need careful 0/1 and HDR edge handling; keep existing clamping choices documented and test.

### WP2-6 — Implement explicit straight-alpha Porter-Duff modes
- **WP/deps:** WP2; `WP2-1`, `WP2-5`. Files: `fractalchemy/compositor/nodes.py` (`_porter_duff` only; leaves the node spec/mode list untouched).
- **Change:** Replace ad-hoc equations with an explicit implementation of the six modes already declared in the node spec: `Over`, `In`, `Out`, `Atop`, `Xor`, `Under`. `Over`/`Under` delegate to the shared `_over`/`WP2-5` composite helper rather than duplicating it; all modes compute via straight-alpha reference formulas, return straight RGB safely unpremultiplied, and yield RGB 0 when output alpha is 0. Preserve parameter defaults, mode names and socket keys; add no new modes.
- **Acceptance:** Each of the six modes matches an independent straight-alpha reference on small synthetic arrays including partial/zero/fully transparent alpha; source/dest contributions and output alpha exact within tolerance; zero-alpha outputs have RGB 0.
- **Compatibility:** Correctness fix intended; mode names/defaults unchanged.
- **Test targets:** parameterised reference test for exactly `Over`, `In`, `Out`, `Atop`, `Xor`, `Under`; zero/opaque matrices; symmetry checks (e.g. XOR/Over vs Under).
- **Risk:** Only the six declared modes are in scope; do not invent Clear/Plus/Source Over modes without a separate plan.

### WP2-7 — Audit/classify every processor and add a coverage guard
- **WP/deps:** WP2; `WP2-2`–`WP2-6`. Files: `fractalchemy/compositor/nodes.py` (near `NODE_KINDS`/`_DEFINITIONS`/processors); tests in `tests/test_compositor_typed.py` or new `tests/test_compositor_alpha.py`.
- **Change:** Add explicit metadata `nodes.ALPHA_CLASSIFICATIONS: dict[str, str]` whose keys are exactly `set(NODE_KINDS)` and values are in `{"pointwise","spatial","composite","explicit","raw"}`, plus `alpha_category(kind)` (mapped category or `KeyError`) and `alpha_coverage_problems(kinds)` (lists unclassified/unknown-category kinds; `[]` for all `NODE_KINDS`). Pinned families: spatial filters listed in the WP2 ownership matrix map `"spatial"`; blend/composite kinds map `"composite"`; geometry/resampling kinds map `"explicit"`; grades/generators/channel ops map `"pointwise"`; the `"raw"` set is exactly `{"input","viewer","time","value","math","map_range","scalar_clamp","scalar_mix","compare","switch_data"}`; every remaining kind maps to one of the five categories. Audit all `_DEFINITIONS` processors for hidden alpha assumptions; fix mask/matte/key/edge paths (masks stay 2-D, matte application changes straight alpha only). Add an AST guard proving no ad-hoc RGB-slice×alpha formulas or local `1e-8` guards remain outside the explicit `_premultiply`/`_unpremultiply` wrappers and shared alpha helper calls. Update helper docstrings and `__all__` as needed.
- **Acceptance:** `ALPHA_CLASSIFICATIONS` covers every `NODE_KINDS` kind with exact category membership/pinned `"raw"` set; `alpha_category`/`alpha_coverage_problems` behave as pinned; synthetic extra kind is reported; no duplicate premultiply formulas outside helpers/wrappers; existing broadness/processor coverage test passes.
- **Compatibility:** Behaviour-preserving for correctly classified processors; appearance changes already documented from earlier WP2 tasks.
- **Test targets:** coverage/classification test over all `NODE_KINDS`; grep-style/unit check for duplicate premultiply formulas; sample fringe tests for matte/key/stroke paths; mask ops stay 2-D and unaffected.
- **Risk:** Classification might be contested for mask/key nodes; keep categories minimal and document each exempt kind in table comments.

### WP2-8 — Document WP2 alpha contract and appearance changes
- **WP/deps:** WP2; `WP2-1`–`WP2-7`. Files: `docs/compositor.md` (pipeline/alpha section; affected node list); `TASK_STATE.md` (WP2 log).
- **Change:** Add a clear “Image contract and alpha” section stating linear straight-alpha `Value` images, safe-alpha helpers, premultiplied filtering/resampling/compositing, explicit Porter-Duff modes, and that graphs with transparent bright hidden RGB or semi-transparent blends intentionally produce corrected appearance. List affected node families. Update any node descriptions that implied alpha-only morphology or old blending if changed. Record verification/exit status.
- **Acceptance:** Docs match final implementation and listed intentional appearance changes; coverage test referenced; WP2 exit criteria verified (fringe tests, formula references, opaque grading unchanged).
- **Test targets:** doc review; run WP2 tests + existing pointwise/grading tests.
- **Risk:** Ensure WP4 colour-appearance notes don’t conflict; keep cross-links.

---

## WP3 — Real raster domains for dimension-changing nodes

Domain contract (D2): every value array owns its shape; `EvalContext.width/height` is only the source/reference domain. Every kind declares exactly one policy — `inherit`, `generator`, `explicit`, `combine`, or `data` — with `domain_input` for `combine` and `fit_aux_inputs` metadata for combine kinds. Auxiliary spatial inputs are resampled only where the policy says so; nothing is implicitly stretched to the source canvas.

### WP3-1 — Declare domain-policy metadata for every node kind
- **WP/deps:** WP3; none (metadata only; can parallel WP2). Files: `fractalchemy/compositor/nodes.py` (`NodeKind`, `_DEFINITIONS`, `_image_node`/helper constructors, new `DomainPolicy`/`DOMAIN_POLICIES`); `fractalchemy/compositor/__init__.py` exports.
- **Change:** Add `DomainPolicy(policy: str, domain_input: str | None = None, fit_aux_inputs: bool = False)` (frozen dataclass) and `DOMAIN_POLICIES: dict[str, DomainPolicy]` covering every `NODE_KINDS` key; `domain_policy(kind)` returns the declaration or raises `KeyError`. Policies are exactly `inherit`, `generator`, `explicit`, `combine`, `data`. Pinned classifications: generator = `input`, `color`, `gradient`, `checker`, `grid`, `noise`, `voronoi`, `wave`, `bricks`, `shape`, `read_image`, `constant_mask`, `noise_mask`, `time`, `rectangle_mask`, `ellipse_mask`, `value`; explicit = `crop`, `resize`, `reformat`, `rotate90`, `tile`, `border_extend`; data = `viewer`; combine = `copy_alpha`, `copy_rgb`, `set_alpha`, `displace`, `stmap`, `defocus`, `channel_boolean`, `combine_rgba`, `combine_rgb`, `combine_hsva`, `combine_pass`, `mix`, `merge`, `alpha_over`, `alpha_under`, `porter_duff`, `key_mix`, `z_combine`, `depth_merge`, `dissolve`, `difference`, `light_wrap`, `drop_shadow`, `stroke`, `texture_overlay`, `premultiplied_merge`, `mask_combine`, `chroma_key`, `difference_key`, `despill`, `edge_extend`, `holdout`, `mask_mix`, `switch`, `math`, `scalar_mix`, `compare`, `switch_data`; every remaining kind is `inherit`. Every `combine` names a declared input socket in `domain_input` (`mix/alpha_over/alpha_under/porter_duff/key_mix/light_wrap/premultiplied_merge -> "bg"`, `merge/dissolve/difference -> "b"`, etc. per the test table). `fit_aux_inputs` is `True` for every combine kind with any spatial socket besides `domain_input` except `switch`/`switch_data`; `False` for scalar-only utilities and switches.
- **Acceptance:** Every `NODE_KINDS` kind has a policy declaration; exact family sets above; every `combine` declaration names an existing input socket; `fit_aux_inputs` matches the pinned predicate; no processor behaviour changes yet.
- **Compatibility:** Additive metadata; serialisation unaffected.
- **Test targets:** coverage test over `NODE_KINDS`; exact family set equality; socket existence check for combine `domain_input`; `fit_aux_inputs` matrix; dataclass defaults/unknown-kind `KeyError`; serialisation unchanged.
- **Risk:** `read_image` remains intentionally generator/source-resolution; update the table only with matching metadata/docs/tests.

### WP3-2 — Make conversions domain-aware and remove implicit stretching
- **WP/deps:** WP3; `WP3-1`, WP2 helpers. Files: `fractalchemy/compositor/nodes.py` (`_fit_shape`, `_fit_channels`, `to_image`, `to_mask`, `to_scalar`, `to_vector`, `_resized`, `process_node`, `EvalContext`).
- **Change:** Separate explicit resize/resample utilities (`_fit_shape`/`_fit_channels` remain for intentional rescaling and tests) from conversion/coercion. Pin conversions `to_image(value, context, domain=None, *, fit=False)`, `to_mask`, `to_scalar`, and `to_vector(value, context, channels=3, domain=None, *, fit=False)`: without `fit`, an existing image/mask keeps its own shape; with target `domain=(height,width)` and `fit=True`, explicit resampling occurs; scalar/colour constants broadcast to the requested domain (or context when no domain is supplied). Add `resolve_domain(policy, inputs, context, supplied=None) -> tuple[int,int]` with pinned precedence: inherit = primary/declared input's own shape → declared combine socket shape → context; generator = context; explicit = `supplied`; combine = declared `domain_input` array shape → context when absent, recording a diagnostic on context for a missing supplied/domain socket. `to_mask` from an image takes alpha at the resolved domain; `to_scalar`/`to_vector` broadcast likewise. Missing primary input records a diagnostic and returns transparent/default zeros at context domain. `process_node` must not coerce outputs back to context dims; it validates returned shapes/channels and rejects empty/wrong-channel outputs. Add an explicit migration checklist grouping all processors by family (source, pointwise, spatial, geometry, combine, mask/channel utilities, data-only) and naming how each calls the new target API; `3.3`–`3.5` implement the families. Keep legacy positional signatures working only through the transition and test representative `to_mask(image)`, scalar utility, missing-primary and mismatched-domain cases. Document semantics in docstrings.
- **Acceptance:** Existing conversion tests for colour/scalar/mask broadcasting still pass with explicit target/context; `to_image(existing_image, context)` no longer changes dimensions when image differs from context; no processor relies on implicit `to_image` resize; pointwise grades preserve input shape; scalar/mask fields align to resolved domain; exact `resolve_domain` precedence matrix passes. (Most processor migrations land in `3.3`–`3.5`; this task establishes API + representative tests.)
- **Compatibility:** Core internal API change; Qt-free; tests checking `_fit_shape`/`_resized` remain valid. Intentional break only for graphs relying on implicit stretching.
- **Test targets:** conversion shape tests (own shape without `fit`; explicit `fit=True` reference resample; colour/mask/scalar/vector broadcast to supplied domain; `to_mask` alpha at resolved domain); exact `resolve_domain` matrix including missing declared socket diagnostic; missing-primary default at context + diagnostic; no-cross-domain implicit resize; `_fit_shape` legacy bilinear zoom+crop/pad reference; process output shape/channel validation; legacy node-level `process(kind, pixels, params)` shape.
- **Compatibility:** Core internal API change; Qt-free; tests checking `_fit_shape`/`_resized` remain valid. Intentional break only for graphs relying on implicit stretching.
- **Test targets:** conversion shape tests: image passed through unchanged; colour/mask/scalar broadcast to supplied domain; no cross-domain resize when `fit=False`; `_fit_shape` explicit helper still works; legacy node-level `process(kind, pixels, params)` path holds shape; mismatch behavior documented/tested.
- **Risk:** Large call-site migration; keep a compatibility layer (e.g. default target derived from primary input or context) and do mechanical updates in `3.3`–`3.5`. Ensure masks remain 2-D.

### WP3-3 — Migrate explicit geometry processors and validate their dimensions
- **WP/deps:** WP3; `WP3-2`. Files: `fractalchemy/compositor/nodes.py`: `_crop`, `_resize`, `_reformat`, `_rotate90`, `_tile`, `_border_extend` (and audit `_corner_pin`, `_mirror`, `_offset_wrap`, `_shear`, `_transform`, `_pixelate` for preserve-dimension contract). Use shared alpha-safe resampling from WP2.
- **Change:** Update explicit processors to resolve their input at the input image’s own shape (no context coercion), compute the output shape explicitly, and record/return that shape. Pinned contracts: `nodes.MAX_IMAGE_DIMENSION = 8192`, explicit processors reject non-positive or over-limit dimensions before allocation. Crop uses `x0=min(W-1,max(0,round(x*(W-1))))`, `y0=min(H-1,max(0,round(y*(H-1))))`, `x1=min(W,max(x0+1,round((x+w)*W)))`, `y1=min(H,max(y0+1,round((y+h)*H)))` (Python half-to-even `round`) and slices `src[y0:y1, x0:x1]`, guaranteeing at least one pixel; feather preserves the cropped dims and multiplies a cropped-shape matte into alpha. Resize resamples to exact `(width,height)` using shared alpha-safe interpolation; Reformat implements Stretch/Fill/Fit on an explicit canvas with alpha-safe scaling/transparent padding; Rotate90 swaps dims for 90°/270°; Tile multiplies by tile counts, with `mirror=True` building the 2×2 mirrored block (doubling H/W once) before tiling; Border Extend adds borders with Edge/Wrap/Transparent semantics (`np.pad` edge/wrap, transparent zeros). Keep lossless flips/wraps shape-preserving.
- **Acceptance:** Each explicit node evaluated directly returns arrays with its intended `(H, W, 4)`; exact crop/mirror/tile formulas and pinned shapes pass; Resize 64×48 → `(48,64)`, Rotate90 swaps dims, Border Extend adds borders; transparent edges have RGB 0 and no fringes; zero-radius/identity params preserve inputs.
- **Compatibility:** Intended dimension behaviour change; previously viewer/save stretched back to source. Document formulas/defaults; preserve parameter names/defaults and serialisation.
- **Test targets:** parameterised explicit-dimension tests for every explicit kind including odd sizes, clamped crop bounds/feather, exact mirror/tile replication, 90/270 rotations, reformat fit/fill/stretch letterbox, border modes, alpha-safe resize, invalid/over-limit dimensions rejected before allocation.
- **Risk:** `_fit_shape` uses bilinear `ndimage.zoom(..., order=1, mode="nearest")` plus top-left crop/pad; replacing it for explicit geometry with alpha-safe scaling changes pixel values/edge handling for existing resize graphs (intentional correctness; document semantics in WP8). Enforce `MAX_IMAGE_DIMENSION` before allocating.

### WP3-4 — Ensure generators and source/constant nodes use only the reference domain
- **WP/deps:** WP3; `WP3-2`. Files: `fractalchemy/compositor/nodes.py` source/generator processors (`_color`, `_gradient`, `_checker`, `_grid_node`, `_noise`, `_voronoi`, `_wave_node`, `_bricks`, `_shape`, `_read_image`, `_constant_mask`, `_noise_mask`, `_color_ramp`, `_value`, `_time`, `_scalar_input`; also matte generators like `_rectangle_mask`, `_ellipse_mask`, `_matte_from_depth` classification audit).
- **Change:** Resolve generator domain from `context.height/width` (the source/reference resolution) and construct arrays at that shape; do not read upstream shapes (generators normally have no image input). `_read_image` stays a generator: load/resolve file (WP4-2) and resample into the context domain through the alpha-safe helper (preserving current behaviour that generators default to source resolution), caching by resolved path/key. Scalar/vector/value constants and masks use context domain; `_scalar_input` defaults to context shape and when reading scalar inputs from an image should use the caller/domain shape (coordinate with combine nodes). Add tests that generators placed downstream of a Resize/Crop still output source-resolution grids (D2 explicit rule).
- **Acceptance:** For a source of dimensions `(Hs, Ws)`, every generator output has context dimensions regardless of upstream resized shape; grid/pattern coordinates use context width/height; read_image resamples to context dims; scalar/vector constants have context shapes; no generator references a resized input domain.
- **Compatibility:** Preserves existing generator defaults; removes accidental context-shape coupling.
- **Test targets:** generator test data-driven loop: after a Resize node, Color/Gradient/Checker/Noise/Shape/Time/Value outputs equal source-resolution shapes (and values match standalone generator); read_image output context dims; constant/noise mask shapes; scalar utility output shapes.
- **Risk:** `noise`/voronoi RNG uses context dims; verify determinism with seeds unaffected at source resolution. `_shape_mask` uses context; ensure explicit Crop feather path passes its own context.

### WP3-5 — Implement combine policies and auxiliary-input resampling
- **WP/deps:** WP3; `WP3-1`, `WP3-2`. Files: `fractalchemy/compositor/nodes.py` combine/multi-input processors (`_mix`/`merge`, `_alpha_over`, `_alpha_under`, `_porter_duff`, `_switch`, `_key_mix`, `_z_combine`, `_dissolve`, `_difference`, `_light_wrap`, `_drop_shadow`, `_stroke`, `_texture_overlay`, `_premultiplied_merge`, `_channel_boolean`, `_set_channel`, `_combine_rgb`, `_combine_rgba`, `_combine_hsva`, `_separate_*`, `_mask_combine`, `_mask_mix`, `_holdout`, `_alpha_matte`, `_matte_cleanup`, `_edge_extend`, `_math`/`_compare`/`_scalar_mix`, and any others flagged `combine` in `WP3-1`).
- **Change:** For each combine kind, resolve output domain from its declared `domain_input` (context fallback only when that input is absent, with diagnostic where required). For kinds with `fit_aux_inputs=True` (all spatial multi-input kinds except `switch`/`switch_data`), resample auxiliary image inputs to the domain with the shared alpha-safe resampler and broadcast masks/scalars/colours; never resize the output. For `switch`/`switch_data`, only the selected socket supplies the output (selected branch's shape/type); unselected branches are not pulled. Scalar-only utilities/math broadcast scalar constants only and reject mismatched spatial inputs with a diagnostic rather than silently resampling. Ensure outputs use the declared domain shape and document the socket-wins table.
- **Acceptance:** Every combine kind fed domain `(H1,W1)` and aux `(H2,W2)` outputs `(H1,W1)` (or selected branch shape for switch); `fit_aux_inputs=True` aux resampled alpha-safely with no hidden-RGB fringe; `fit_aux_inputs=False` switch/utilities follow pinned selection/broadcast/rejection behavior; masks stay 2-D aligned; no context-sized override; missing primary falls back context with diagnostic.
- **Compatibility:** Intended correctness change for mismatched-domain graphs; document which socket controls each combine node; existing same-size graphs unchanged except alpha/colour corrections from WP2/WP4.
- **Test targets:** per-combine-kind shape matrix; `fit_aux_inputs` matrix and socket-wins assertions; mismatched aux resample value/hidden-RGB test; switch/utility pinned behavior; missing-primary fallback context shape.
- **Risk:** Keep one shared helper and avoid per-node ad-hoc resizes; coordinate `_scalar_input` target shape with domain resolution.

### WP3-6 — Make evaluator, viewers, facts, and save honour actual output dimensions
- **WP/deps:** WP3; `WP3-2`–`WP3-5`, WP1 save path. Files: `fractalchemy/compositor/evaluate.py` (`GraphEvaluator.viewer_image`, `evaluate`, `evaluate_all`, `recipe` if needed); `fractalchemy/ui/compositor/window.py` (`_evaluate`, `_show_facts`, `_write`/save, status text); `fractalchemy/ui/compositor/panel.py` (`FactsPanel.set_composite`); `fractalchemy/ui/compositor/canvas.py` (preview display scaling only; no resize of raw arrays).
- **Change:** Remove the final coercion in `GraphEvaluator.viewer_image` (`to_image(value, context)` → conversion that preserves socket array shape, returning None when unwired as today). `evaluate`/`evaluate_all` return arrays with actual evaluated shape. Window uses composite shape for facts (already), status message (currently uses `self.image.size_text` — change to evaluated output size), canvas preview scaling, and save (raw composite dimensions passed to writer; PNG/EXR actual dimensions). Multi-viewer outputs may have different sizes; each paints at its own dims; active viewer facts report that viewer’s actual dims; save uses active viewer’s actual array. Keep recipe text schema unchanged (do not claim one shared source dimension). Ensure canvas node preview thumbnails still render arbitrary aspect ratios within node frames; inspect viewer later uses raw dims.
- **Acceptance:** Crop/Resize/Reformat/Rotate90/BorderExtend/Tile outputs keep dims through `evaluate`, `evaluate_all`, `GraphEvaluator.viewer_image`, `CompositorWindow` canvas/facts, and `_write` to PNG/EXR; facts show actual output size; multi-viewer with different dims works; unwired viewer still None.
- **Compatibility:** Intended change; tests asserting source dims for these nodes update. Canvas QImage creation must handle large/empty safely.
- **Test targets:** pipeline shape tests via evaluate and evaluate_all; typed multi-viewer differing-size test; window test saves resized/cropped composite and reads back dimensions; facts text shows output dims not source dims; status bar message reflects composite size.
- **Risk:** `QImage` conversion requires contiguous & valid shape; ensure `rgba_to_qimage` handles arbitrary output dims; prevent viewers from assuming source dims.

### WP3-7 — Own the structured diagnostic model and shape-failure contract
- **WP/deps:** WP3; `WP3-2`–`WP3-6`. Files: new `fractalchemy/compositor/diagnostics.py` (or definitions in `evaluate.py`); `fractalchemy/compositor/evaluate.py` (`GraphEvaluator._compute`/node error capture, `EvaluationError`, legacy vs isolated mode); `fractalchemy/compositor/nodes.py` (shape/channel validation, diagnostic hook in `EvalContext`); `fractalchemy/compositor/__init__.py`; `fractalchemy/ui/compositor/window.py`/`panel.py` only to stop discarding all images on one failure.
- **Change:** Define the **single** Qt-free diagnostic model used by all later WPs: `EvaluationDiagnostic(severity, node_id, kind, title, message, detail="", fatal=False)` and `EvaluationError(diagnostic)`. `GraphEvaluator(graph, image, source_path="", frame=0, *, isolate=False, diagnostics=None)` gets an optional diagnostics list/sink and an isolate mode. Legacy `evaluate`/`evaluate_all` run strict by default and raise `EvaluationError` on fatal node/processor/shape failures (wrapping the original exception text), preserving their existing return signatures; the job/isolated API added in WP5 catches per-node failures into diagnostics, substitutes that node's safe default outputs, and keeps evaluating other branches/viewers. Add explicit checks where silent stretching previously masked problems: non-positive/over-limit explicit dimensions, empty/invalid output arrays, wrong channel count, and strict shape incompatibilities. Validation problems stay in `Graph.validate()` as a separate list; evaluation diagnostics are separate records displayed alongside them. Window evaluation path uses the isolated/diagnostic-aware helper so one failing output does not blank unrelated viewers; show node id/title and message in status/facts. `WP4-2`, `WP4-3`, `WP5-1`, `WP5-4` extend this type rather than defining their own.
- **Acceptance:** Invalid explicit sizes and processor shape/channel failures produce `EvaluationDiagnostic` with node identity; strict legacy calls raise `EvaluationError`; isolated calls record diagnostics and still return unaffected viewer images; window shows the message and remains responsive; diagnostics preserve the underlying exception detail; no duplicate type definitions appear later.
- **Compatibility:** Error behaviour is new for bad graphs; valid graphs unchanged. `EvaluationError`/diagnostic fields are forward-compatible (additive optional detail/severity).
- **Test targets:** strict vs isolated error tests for zero/invalid resize and malformed processor output; diagnostic fields/node identity/detail; unaffected second viewer still renders in isolated mode; window displays diagnostic and stays responsive; validation list remains separate; clean graph yields no diagnostics.
- **Risk:** Do not let strict legacy tests silently become isolated; explicitly test both modes. Keep the error model small and importable without Qt. Ensure isolated failure defaults are shape-correct for downstream nodes (use context domain fallback).

### WP3-8 — Document domain policies and verify WP3
- **WP/deps:** WP3; `WP3-1`–`WP3-7`. Files: `docs/compositor.md` (pipeline domains, explicit geometry node dimensions, combine socket table/behaviour, generator reference-resolution rule, error reporting); `TASK_STATE.md` (WP3 log).
- **Change:** Document the five policies (`inherit`, `generator`, `explicit`, `combine`, `data`), list dimension-changing kinds and their formulas/defaults, list/point to the combine socket-controlling-domain table, state generators always default to source/reference resolution and don’t inherit a resized canvas, and note intentional appearance/dimension changes for old graphs relying on implicit stretching. Record WP3 exit verification.
- **Acceptance:** Docs match implemented metadata and behaviour; WP3 exit criteria automated tests pass (explicit kinds preserve dims through viewer/save, inherit preserves input dims, generators source domain, combine sockets documented/tested, shape failures reported).
- **Test targets:** doc review; run WP3 dimension/domain tests + existing compositor suites.
- **Risk:** Keep the combine policy table compact/generated or clearly grouped to avoid stale docs; update `recipe`/node docs if any dimensions mentioned.

---

## WP4 — Linear colour parameters, honest sources, frames, and source-switch undo

### WP4-1 — Decode colour parameters from sRGB display to linear at consumption
- **WP/deps:** WP4; `WP1-1` (shared `colour.py`, which already owns `decode_colour_param`). Files: `fractalchemy/compositor/nodes.py` (`_colour`, `_normalise_colour`, `parse_colour`, all `_colour(` call sites, `_color_space` audit); `fractalchemy/ui/compositor/panel.py` (colour editor stays display-coded); `fractalchemy/compositor/__init__.py`.
- **Change:** Keep colour params stored/displayed as human-readable `#rrggbb`/`#rrggbbaa` hex; `parse_colour`/`_normalise_colour` remain display-coded for UI and validation (`graph.py` uses `parse_colour`). Wire all consumers to `WP1-1`'s `decode_colour_param` (parses RGB, applies shared sRGB EOTF, leaves alpha untouched, returns float32); do not add a second transfer function. Make `_colour()` return linear RGB(A) values and update every consumer: `_tint`, `_split_toning`, `_gradient_map`, `_drop_shadow`/`_stroke`, `_chroma_key`/`_luma_key`, `_color`, `_gradient`, `_checker`, `_grid_node`, `_bricks`, `_shape`, `_color_ramp`, plus any found by grep. Verify numeric/socket colour inputs are not double-decoded. `_color_space` remains an explicit image conversion using WP1-1 transfer functions and must not be removed or double-applied; test its distinction from colour-param decoding.
- **Acceptance:** `#808080` consumed by a colour node produces linear RGB ≈ 0.21586 (tolerance) with alpha unchanged; `#000000` and `#ffffff` remain 0 and 1; `#rrggbbaa` alpha preserved in `_color` and colour-only consumers; existing graphs loads unchanged but intentionally render darker; opaque white/black node outputs unchanged. No display-coded `_colour` lookup remains in processors.
- **Compatibility:** Intentional appearance correction for all colour params (D4); record in `docs` and release/migration notes. Preserve parameter storage format and UI display.
- **Test targets:** decode numeric tests `#808080`→≈0.216, endpoints, alpha preserved; `_color`/`_tint`/`_gradient_map`/`_split_toning`/`_stroke`/`_chroma_key`/`_color_ramp` sample outputs linearised; `_color_space` converts an image once and is not double-applied to a Color node; panel colour editor round-trips display hex; graph validation accepts colour params; white/black/opaque regressions.
- **Risk:** Some consumers (e.g. `_tint` mixing, `_split_toning` shadows/highlights, `_stroke` colour) assume linear blend; linearising all at consumption is correct per D4. Check defaults/params that are not hex strings (e.g. colour_value sockets) and avoid double-decoding socket colour inputs.

### WP4-2 — Resolve Read Image paths relative to the source and surface load diagnostics
- **WP/deps:** WP4; `WP3-7` diagnostic model; `WP4-1` not required. Files: `fractalchemy/compositor/nodes.py` (`_read_image`, `EvalContext`/`process_node`/`_processor` diagnostic hook); `fractalchemy/compositor/images.py` (`load_image`/`ImageLoadError` unchanged or helper); `fractalchemy/ui/compositor/panel.py` (`PropertiesPanel`/Facts diagnostics); `fractalchemy/ui/compositor/window.py` (`_browse_read_image`, evaluation diagnostics display).
- **Change:** Add a deterministic path resolver: `Path(raw).expanduser()`; absolute paths as-is; relative paths resolve against `Path(context.source_path).parent` when `context.source_path` is non-empty, otherwise against `Path.cwd()`. Store/persist the path exactly as written (no rewriting). Empty path `""` returns transparent zeros at the context domain with no diagnostic and no `load_image` call. Do not swallow failures silently: missing/unreadable files, decoder failures (`ImageLoadError`, OSError, ValueError), and unsupported dimensions record the single `EvaluationDiagnostic` naming node id/title/path/reason; isolated evaluation returns transparent/default at context domain so other outputs remain previewable, strict raises per WP3-7. Cache by resolved path within the job/context; do not negatively cache missing files (missing file created later loads on a fresh job/context or window refresh with a new source token).
- **Acceptance:** Relative Read Image path resolves against source directory (or cwd when no source); absolute works; persisted param stays relative; empty path is transparent with no diagnostic; missing/unreadable/bad-decoder emits one diagnostic and does not crash; other branches render; valid `read_image` output shape context dims preserved with alpha-safe resize.
- **Compatibility:** Existing saved relative paths now resolve meaningfully; previously silent missing files become visible diagnostics (intended). Empty path default preserved.
- **Test targets:** tilde/relative/absolute/cwd resolution and stored param unchanged; empty path no diagnostic; missing/corrupt diagnostics with transparent at context dims and other viewer previewing; missing file created later not negatively cached; one `load_image` call per resolved path/context cache; pinned read-image test updated; UI shows message in facts/properties/status.
- **Risk:** Define fallback cwd only when `source_path` is empty; avoid duplicate diagnostics per node per evaluation.

### WP4-3 — Wire diagnostics through the evaluator and window UI
- **WP/deps:** WP4; `WP3-7` diagnostic model, `WP4-2`. Files: `fractalchemy/compositor/evaluate.py` (diagnostics sink/isolation adapter returning images + diagnostics; no new type); `fractalchemy/compositor/nodes.py` (record diagnostics from EvalContext); `fractalchemy/compositor/__init__.py`; `fractalchemy/ui/compositor/window.py` (`_evaluate`, facts/status); `fractalchemy/ui/compositor/panel.py` (`FactsPanel.set_problems` plus a diagnostics display; `PropertiesPanel` selected-node diagnostics).
- **Change:** Transport the single `EvaluationDiagnostic` model from `WP3-7` through `GraphEvaluator` and an additive helper/result used by the window; do not define a second record. Keep `evaluate`/`evaluate_all` signatures and strict behaviour unchanged. Record Read Image path/load failures, domain/shape failures and processor failures with severity, node id/kinds, message/detail; recoverable warnings do not abort isolated evaluation. Window uses the diagnostics-aware isolated path, shows a concise status plus a diagnostics list identifying the node, and shows the selected node's diagnostics in Properties. Validation problems and evaluation diagnostics are displayed as two labelled groups (not merged). Theme recolour re-displays both. Keep unaffected viewers previewable.
- **Acceptance:** Missing Read Image and shape/processor failures appear as diagnostics with node id/title in core and UI; valid graphs produce none; multiple diagnostics coexist; selected node shows its own; validation problems remain separate; facts/status update without crashing; unaffected viewer remains visible in isolated mode.
- **Compatibility:** Additive diagnostic transport; legacy evaluate/evaluate_all return types unchanged and still raise in strict mode; UI text updated.
- **Test targets:** diagnostics transport for missing Read Image/invalid size/runtime processor exception; distinct node identities; window facts + properties display; clean graph has no diagnostics; validation still shown separately; theme recolour preserves both; other viewer previews.
- **Risk:** Keep diagnostic collection thread-safe for the WP5 worker (plain list/sink passed per job, no globals). Avoid duplicate warnings for identical failures per node.

### WP4-4 — Make Time nodes use evaluation frame + stored offset (migration-compatible)
- **WP/deps:** WP4; none (independent). Files: `fractalchemy/compositor/nodes.py` (`time` NodeKind definition ~line 297, `_time` ~line 2631, `default_params`/param validation if defaults); `fractalchemy/compositor/evaluate.py` (`GraphEvaluator` context frame already exists, ensure default frame 0); `fractalchemy/ui/compositor/panel.py` label rendering.
- **Change:** Define Time output = `context.frame + offset`, where context frame defaults to 0 and stored offset lives in existing key `"frame"`. Change the new-node ParamSpec to key `"frame"`, label `"Offset"`, min `0`, max `100000`, default `0`, step `1`, integer type (only default/label change; bounds/key/type preserved). Remove `context.frame or 1` and stored-param-overrides-context quirk; missing param means offset 0. Direct processor arithmetic accepts any numeric offset/frame (e.g. `-3` + frame 2 → `-1.0`); ParamSpec validation clamps UI controls to `[0,100000]`. Saved `"frame"` values are offsets and are not rewritten. Recipe uses the retained key: exact lines `- Time: frame=<value>` (e.g. `- Time: frame=0`, `- Time: frame=5`, `- Time: frame=7`). Scalar field uses context domain (WP3).
- **Acceptance:** Offset 5 with frame 10 emits 15; default 0 at frame 0 emits 0 (not 1); direct negative/non-integer arithmetic matches pinned tests; saved `{"frame": 7}` emits `evaluation_frame + 7`; recipe lines exact; default node emits 0 and downstream frame changes respond.
- **Compatibility:** Intentional behaviour change: new default emits 0 at frame 0; saved values remain offsets; no serialization rewrite.
- **Test targets:** `_time`/processor offset/frame combinations; default params/ParsSpec bounds-label-key; frame 0/5/7 and non-integer/negative direct arithmetic; saved v1/v2/v3 migration; exact recipe lines; domain shape.
- **Risk:** Verified old default 1 with no existing Time-default test; keep key `"frame"` for migration and recipe output.

### WP4-5 — Add the current-frame control to the window and thread it through evaluation
- **WP/deps:** WP4; `WP4-4`. Files: `fractalchemy/ui/compositor/window.py` (`__init__`, `_build_actions`/`_build_layout`, `_connect`, `_evaluate`, `_on_changed`, `save_state`/`_load_settings` if persisting, status/facts); `fractalchemy/ui/compositor/panel.py` if frame shown; `fractalchemy/config.py` only if constants needed.
- **Change:** Add a compact current-frame control (`window.frame_spin`, `QSpinBox`, tooltip exactly `"Evaluation frame"`, integer, default 0, single step 1, minimum 0, maximum 100000) plus `window.frame`/`set_frame`. Frame is session state (not persisted in QSettings); changing it sets `self._frame` and schedules re-evaluation through the existing timer/seam path, passing `frame` to evaluation/job. New source paths reset frame/spin to 0; same-path refresh/reload preserves current frame. Frame changes preserve graph and undo history. Use the `wait_for_evaluation`/`evaluate_sync` seam owned by WP5-5 without designing a competing seam.
- **Acceptance:** Control exists/defaults 0; setting frame re-evaluates and changes Time-dependent output; frame passed to job; graph/undo unchanged; new source resets frame 0, same-path refresh preserves; no source/no QSettings frame key; existing tests default frame 0 pass; close/hide clean.
- **Compatibility:** New UI; default frame 0; session-only state; no graph/QSettings persistence.
- **Test targets:** frame control/default/range/tooltip; frame change passes kwargs and updates output; new source resets/same-path preserves; undo/graph unchanged; session-only reopen resets 0/no frame key; no source and cleanup safe.
- **Risk:** WP5 async job must snapshot current frame; keep `self._frame` single source of truth.

### WP4-6 — Clear undo/redo history when the source image switches
- **WP/deps:** WP4; none (independent). Files: `fractalchemy/compositor/document.py` (`CompositorDocument.set_source_path`, undo stack internals, gesture state, listeners); `fractalchemy/ui/compositor/window.py` (`open_with_path` comment/docstring and action refresh); tests `tests/test_compositor.py:226` (`test_setting_a_new_source_keeps_the_graph_and_its_history`) and `tests/test_compositor_window.py` (`test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path`); both are intentionally updated here per the `WP8-3` ledger.
- **Change:** Resolve contradiction in favour of D8/plan: `set_source_path` keeps the current graph (and persists it under new path as today) but clears `_undo` and `_redo` stacks and any pending/active gesture state (`_gesture`/`_gesture_recorded`); notify listeners so undo/redo actions refresh disabled. If switching to the same path, keep the current early-return no-op (don’t clear history when path unchanged — test it). `open_with_path` keep_graph path uses this; update misleading docstring “and its undo history, stays”. Make sure `save_state`/persistence and graph storage for old/new path still follow existing tests (graph copied to new path). When a source switch happens during a gesture, close gesture safely. `replace_graph`/`set_graph` already reset history; verify consistency.
- **Acceptance:** After editing graph on source A then switching to source B with keep_graph, node setup remains and persists to B, but `can_undo`/`can_redo` false and undo cannot restore/change history from A; listener fired once; same-path switch remains an early-return no-op preserving history; `open_with_path(B, keep_graph=False)` loads B's stored graph if present else a new default graph, clears history, resets frame/spin to 0, and leaves A's stored graph unchanged. Both pinned test function names are retained with updated assertions and docstring ledger notes.
- **Compatibility:** Intentional fix per D8/plan; update the two tests asserting old history retention to assert graph retention + empty history. Docs note.
- **Test targets:** core `set_source_path` keeps graph + clears undo/redo + notifies; same-path preserves history; pending gesture closes safely; window source switch keeps setup, disables undo/redo, cannot undo previous edits; persistence under new path; fresh open restores stored/default graph and resets frame/history.
- **Risk:** `CompositorWindow.open_with_path` calls `_persist` before/after; ensure clearing undo doesn’t revert graph or lose pending changes. Check `document._undo/_redo` structure and gesture fields before editing.

### WP4-7 — Update Facts/Properties UI for diagnostics, frames, and honest save wording
- **WP/deps:** WP4; `WP1-4`, `WP3-7`, `WP4-2`, `WP4-3`, `WP4-5`. Files: `fractalchemy/ui/compositor/panel.py` (`FactsPanel.set_source`, `set_composite`, `set_problems`; new diagnostics area; `PropertiesPanel` diagnostic display); `fractalchemy/ui/compositor/window.py` (`_show_facts`, `_evaluate`, `_read_source`, `_browse_read_image`).
- **Change:** Consolidate UI text so facts panel clearly shows source path/error, actual composite dimensions/viewer/active output, current frame, validation problems, and evaluation diagnostics as separate labelled groups; remove/update stale “saved as display-referred 16-bit” wording to match WP1 linear EXR vs display LDR; properties panel shows selected node's diagnostics from the shared record and colour/file params usefully (e.g. resolved Read Image error hint without rewriting stored path). Keep `FactsPanel` methods compatible and add `set_diagnostics` called by window; update UI tests/monkeypatch expectations. Ensure panel errors remain visible after theme recolour (`_recolour` re-shows facts/diagnostics).
- **Acceptance:** Facts reflect actual dimensions, source errors, diagnostics, and accurate save description; selected node with missing Read Image shows its diagnostic in properties/facts; theme change/recolour preserves diagnostics; no diagnostic/validation loss after undo/redo/evaluate.
- **Compatibility:** UI wording intentionally corrected; tests updated. Panel public API additive where possible.
- **Test targets:** facts text for composite/save wording; missing Read Image message visible in facts and properties; theme recolour keeps diagnostics; validation problems + diagnostics both listed; multi-viewer active label and dims.
- **Risk:** WP7 inspect viewer will dock/share properties layout; keep panel signals and layout adjustments minimal and document new API for later integration.

### WP4-8 — Document colour/frame/source changes and migration notes (WP4)
- **WP/deps:** WP4; `WP4-1`–`WP4-7`. Files: `docs/compositor.md` (colour parameters linearisation with `#808080` example, Read Image resolution + errors, Time offset/frame control, source-switch undo rule, diagnostics UI); `TASK_STATE.md` (WP4 log); `README.md` if it summarises compositor controls.
- **Change:** Document all WP4 user-visible changes and migration semantics: colour params stored display-coded and linearised at consumption (intentional darkening; white/black unchanged), Read Image relative resolution against source directory + stored path unchanged + diagnostics, Time param key retained as offset with new default 0 and frame control, source switch clears undo/redo while keeping graph, and diagnostic display. Record intentional appearance changes (also referenced by WP8-3). Update any old test/doc claims about silent transparent fallback or “undo history stays”.
- **Acceptance:** Docs accurately describe implemented controls/keys/behaviour and limitations; WP4 exit criteria verified (linear colour numeric test, missing file diagnostics with other output previewable, frame output + Time migration test, source-switch undo test).
- **Test targets:** doc review; run WP4 + compositor suites and UI offscreen tests.
- **Risk:** Coordinate appearance-change list with WP2/WP3/WP8 so each item is stated once in final migration section with cross-references.

---

## WP5 — Asynchronous, incremental evaluation

### WP5-1 — Add the core snapshot evaluation job, cancellation, and result model
- **WP/deps:** WP5; `WP3-7` diagnostic model, `WP4-3` transport. Files: `fractalchemy/compositor/evaluate.py` (additive `EVALUATION_VERSION`, `EvaluationResult`, `EvaluationCancelled`, job function); `fractalchemy/compositor/nodes.py` (`EvalContext` cancellation/diagnostic hook); `fractalchemy/compositor/__init__.py`; `fractalchemy/config.py` only if constants needed.
- **Change:** Define Qt-free `evaluate_job(graph, image, *, source_path="", frame=0, cache=None, cancel=None, diagnostics=None, source_token=None) -> EvaluationResult`, `EVALUATION_VERSION`, `EvaluationCancelled`, and `EvaluationResult` dataclass fields `images: dict[str, np.ndarray | None]` (keyed by viewer id), `diagnostics`, `failed_nodes: frozenset[str]`, `graph` (snapshot), `source_token`, `frame`, `completed`, `cancelled`. It deep-copies the graph and input image at job start; result arrays are fresh copies detached from cache/input arrays. Cancellation checks occur exactly at job start, before each node computation, and before pulling each required input link in declaration order; truthy `cancel()` aborts before the action. `EvaluationCancelled` raised by the cancel callable or a processor is caught and returns the cancelled result. A cancelled result always has `cancelled=True, completed=False, images={}, diagnostics=[], failed_nodes=frozenset()`, echoing snapshot/source_token/frame; no exception escapes. Use existing per-node memoisation (`node_id -> output dict`), not per-socket. Isolated mode turns per-node failures into diagnostics with safe default outputs; legacy `evaluate`/`evaluate_all` remain strict and raise.
- **Acceptance:** Snapshot/input/result mutations do not affect subsequent jobs or cache; result fields correct for success/isolated failure/cancellation; cancellation call count/checkpoints exact and no further processors run; each reachable node (including shared upstream across viewers/downstream failure/muted branches) computed at most once; unwired/empty graphs return None/empty with no diagnostics; legacy strict tests unchanged.
- **Compatibility:** Additive core API; Qt-free. No new diagnostic type. No proxy fields.
- **Test targets:** exact signature/fields; snapshot array/dict isolation; isolated failure vs strict raise; deterministic cancel checkpoint/abort matrix and exception path; shared upstream once incl. failing/muted branches; unwired/empty safe; result/cache copy separation.
- **Risk:** Copy graph/input at job start and copy outputs on store/retrieve; cancellation granularity is between nodes/inputs (C/SciPy calls not interruptible).

### WP5-2 — Implement the bounded session cache with upstream fingerprints
- **WP/deps:** WP5; `WP5-1`, `WP3` domain metadata, `WP4-4` frame. Files: new `fractalchemy/compositor/cache.py`; `fractalchemy/compositor/evaluate.py` (fingerprint + cache lookup/store in `GraphEvaluator.node_outputs`); `fractalchemy/compositor/__init__.py`; `fractalchemy/config.py` (cache budget constant).
- **Change:** Implement `NodeCache(limit_bytes: int)` (`limit_bytes >= 0`, else `ValueError`) with `get/put/clear/stats` and frozen `CacheStats(entries, bytes, limit_bytes)`; no module-global state. Entry bytes = exact sum of `value.array.nbytes` over all `Value`s in its output dict (overhead excluded). `put`/`get` deep-copy dicts and arrays; hits and puts update LRU recency. Putting size `S <= limit_bytes` evicts LRU until `bytes + S <= limit_bytes` (exact-limit item stored after eviction); `S > limit_bytes` is not stored and leaves existing entries/bytes untouched; limit 0 stores nothing. Implement `fingerprint_node(node, input_fingerprints, *, source_token, source_shape, frame, domain, version=EVALUATION_VERSION) -> str` as a 64-char lowercase SHA-256 over canonical JSON containing kind, canonical params, each declared input socket in declaration order with fingerprint or distinct null sentinel, source_token (canonical JSON with `default=repr`), source_shape, frame, domain (`null` when None), `bool(node.muted)`, and `int(version)`; node ids/unrelated metadata are excluded. Job cache keys are these fingerprints; hits return fresh copies; per-job memoisation remains for `cache=None`; graph evaluator uses supplied cache across jobs.
- **Acceptance:** Fingerprint stability/difference matrix exact; independent-branch reuse call counts; invalidation on frame/domain/source shape/muted/source token; LRU byte bound/edge cases; deep copy isolation; disabled-cache output matches; source identity is token not pixel hash.
- **Compatibility:** New module; disabled by default for legacy calls; enabled by the window; no QSettings keys.
- **Test targets:** fingerprint canonical key order/absent/accepted lens/odd params; mutation differences; cache LRU/bytes/oversized/exact-limit/limit-0/negative; copy isolation; branch reuse and invalidation; token identity; uncached equivalence.
- **Risk:** exact nbytes accounting and fresh copies; oversized puts must not clear existing cache.

### WP5-3 — Parameter-aware lazy Switch evaluation and validation
- **WP/deps:** WP5; `WP5-1`. Files: `fractalchemy/compositor/nodes.py` (`required_inputs(kind, params)` helper plus switch/switch_data mapping); `fractalchemy/compositor/graph.py` (`validate()` uses required_inputs per node); `fractalchemy/compositor/evaluate.py` (pull only required links); tests.
- **Change:** Add `required_inputs(kind: str, params=None) -> tuple[str, ...]` in the kind’s declared socket order; unknown kind raises `KeyError`. For both `switch` and `switch_data`: `index = min(4, max(1, int((params or {}).get("index", 1))))` and result is exactly `(f"input{index}",)`. Other kinds return required declared sockets (`combine_rgba -> ()`, `mix/porter_duff -> ("fg","bg")`, `exposure -> ("input",)`, `z_combine -> ("image_a","depth_a","image_b","depth_b")`). `graph.validate()` uses this helper: unselected switch sockets are optional, only selected missing produces one problem naming node title/id and socket key; specs/defaults/socket keys unchanged. Evaluation pulls only required input links; unselected switch branches are never processed even when wired. Missing selected socket has no fallback: strict `evaluate`/`evaluate_all` raise `EvaluationError` with diagnostic `kind="missing_input"`, `severity="error"`, `fatal=False`, `node_id=switch.id`, message naming selected socket; isolated `evaluate_job` records it once, adds switch id to `failed_nodes`, and returns typed zeros (image `(H,W,4)` or scalar `(H,W)` float32).
- **Acceptance:** Exact `required_inputs` matrix/clamp; unselected sockets optional in validation and compute zero calls; selected branch computed/pulled; missing selected strict raises with pinned diagnostic fields, isolated zeros+diagnostic+failed node; switch_data matches; cache changes with selected index; existing specs/tests updated intentionally.
- **Compatibility:** Intentional behaviour correction for missing selected branches; valid graphs unchanged; unselected broken branches no longer fail validation/eval.
- **Test targets:** required_inputs matrix; validation selected/unselected; lazy call counts (strict+job); missing-socket strict/isolated no fallback (switch and switch_data); clamp matrix; cache key across index/branch; specs unchanged.
- **Risk:** Map index to exact socket key, Qt-free helper; missing selected must never fall back to a wired branch.

### WP5-4 — Add `GraphNode.muted` bypass semantics and persistence
- **WP/deps:** WP5; `WP5-1`. Files: `fractalchemy/compositor/graph.py` (`GraphNode.muted`, copy, `to_dict`/`from_dict` tolerant reader optional field, validate); `fractalchemy/compositor/evaluate.py` (mute in `_compute`); `fractalchemy/compositor/document.py` (`set_muted(node_id, muted)`, `toggle_muted(node_id)` via `_apply`); `fractalchemy/compositor/__init__.py`.
- **Change:** Add `GraphNode.muted: bool = False`; `to_dict()` writes `"muted": true` only when true and omits it when false (v2 until `WP6-1`); tolerant `from_dict` defaults missing to false; copy/replace preserve it. Add `nodes.is_spliceable(kind)`: known kind, not `input`/`viewer`, exactly one declared input socket and one declared output socket, both `SocketType.IMAGE` (derived from specs, no hard-coded names). Connected muted spliceable node evaluates its input and returns that exact `Value` with no processor call, no copy and no warning. Muted non-spliceable node returns each declared output's typed safe default on the context domain (image `(H,W,4)`, mask/scalar/depth `(H,W)`, vector/colour `(4,)`, float32) without calling the processor; isolated evaluation/`evaluate_job`/`GraphEvaluator(isolate=True)` emits exactly one `severity="warning", kind="muted", fatal=False` diagnostic per muted node per evaluation, a diagnostics sink receives it, and legacy strict `evaluate`/`evaluate_all` return defaults without raising or fabricating a sink. Disconnected muted spliceable node: isolated job returns safe defaults plus one `kind="muted"` warning (no processor, not in `failed_nodes` because severity is warning); strict raises `EvaluationError` for the missing required input like an unmuted disconnected node. Include muted in cache fingerprints. `graph.validate()` is identical with muted toggled (mute never hides structural problems). Document keys/semantics.
- **Acceptance:** Connected muted single-image node equals bypassed result bit-for-bit with no warning/processor call; muted non-spliceable warns once isolated and returns typed defaults; strict warning-only mute does not raise; disconnected spliceable warn isolated / raise strict; `graph.validate()` unchanged; undo/redo one step; QSettings/preset round-trip preserves muted; old dicts without muted load false; cache key changes; copy preserves.
- **Compatibility:** Additive field/behaviour; existing graphs unaffected; `WP6-1` owns schema version bump.
- **Test targets:** `is_spliceable` predicate matrix; single-input bypass identity and no processor call; non-spliceable typed defaults + single warning + strict no-sink behaviour; disconnected spliceable strict/isolated; cache invalidation; serialization round-trip with/without field; document undo/redo/no-op/protected; validation unchanged; copy.
- **Risk:** Determine spliceable kinds from specs, not hardcoded names; do not invoke processor on muted nodes; Input/Viewer handling in UI deferred to WP7.

### WP5-5 — Run evaluation on a window-owned Qt worker with generation tokens
- **WP/deps:** WP5; `WP5-1`, `WP5-2`, `WP4-5` frame, `WP4-3` diagnostics. Files: new `fractalchemy/ui/compositor/worker.py` (window-owned pool/QThread + QRunnable/signals); `fractalchemy/ui/compositor/window.py` (`_evaluate`, `_on_changed`, `_read_source`, `open_with_path`, `refresh`, `_load_preset`, `reset_to_default`, graph import/recovery hooks, frame change, active-viewer change, display-transform change, `closeEvent`, `hideEvent`, `__init__`, action refresh); tests.
- **Change:** Replace synchronous GUI-thread evaluation with a window-owned async runner: `_timer` single-shot `QTimer` interval `config.COMPOSITOR_EVAL_MS`, `_worker_pool` single-thread `QThreadPool` owned by window (never `QThreadPool.globalInstance()`), monotonic `_evaluation_generation`, and `_job_runner` callable defaulting to `evaluate_job` with signature `(graph, image, *, source_path, frame, cache, cancel, source_token) -> EvaluationResult` invoked off the GUI thread. Debounce timer/requests increment the generation token and snapshot graph/source/path/frame/cache; stale results are cancelled and `_apply_result(result, token)` ignores stale tokens, applying only newest to `_composites`, viewer QImages, composite, facts, diagnostics/status, actions. Every evaluation-triggering entry point advances generation and cancels prior jobs; preset/reset/import/recovery/source switch clear cache per WP5-6. Provide `wait_for_evaluation(timeout=5.0) -> bool` and `evaluate_sync()` deterministic seams; remove `_evaluate_now` from tests and migrate all 16 call sites. **Cleanup:** idempotent `_cleanup_evaluation()` stops timer, advances/cancels generation, waits for owned pool/thread completion, releases cache (`window.cache is None`); call before the `self.parent() is not None` hide branch in `closeEvent` and in `hideEvent`; `save_state()` still runs. Add `compositor_leak_guard`/`assert_compositor_clean` fixture here.
- **Acceptance:** Slow fake job does not block event loop; newest result wins; stale tokens/discarded/cancelled jobs never paint/diagnose; errors surface as error diagnostics without crashing; cancellation between nodes; no compositor-owned QThreads/timers active after top-level close or parented hide; worker executes off GUI thread and touches no widgets; all existing window tests pass via seam.
- **Compatibility:** Internal evaluation becomes async; tests migrate from `_evaluate_now` to deterministic seam. Keep `COMPOSITOR_EVAL_MS`. No global thread pool dependency.
- **Test targets:** owned pool/timer; slow job responsiveness/newest wins; stale token direct+end-to-end triggers; generation cancel/no-apply; error diagnostics; off-GUI thread/source scan; seam migration static scan/no sleeps; parented hide/close cleanup; debounce coalescing; legacy behaviour through seam.
- **Risk:** Global QThreadPool pollutes leak checks; use window-owned single-thread pool and join on cleanup. Single worker serialisation queues newest job; stale job cancelled/discarded.

### WP5-6 — Wire session cache lifecycle and invalidation into the window
- **WP/deps:** WP5; `WP5-2`, `WP5-5`. Files: `fractalchemy/ui/compositor/window.py` (`__init__` cache/source token; `_read_source`, `open_with_path`, `refresh`, `_on_changed`, undo/redo, frame change, active viewer change, cleanup); `fractalchemy/config.py`; tests.
- **Change:** Window owns one `NodeCache` session cache passed to every job (`cache is window.cache`); budget constant `config.COMPOSITOR_CACHE_BYTES`. `_source_token` monotonic int increments in `_read_source`/`open_with_path`/`refresh`; source reload clears cache in place (`window.cache.clear()`) and invalidates Input/dependents. Source switch and graph-replacing actions (successful `_load_preset`, `reset_to_default`, import graph, recover graph) clear the existing cache object in place and advance generation; undo/redo/ordinary edits retain entries and rely on fingerprint invalidation. Pending results are discarded by token; active viewer selection via `canvas.select(viewer_id)` updates `self.composite`/facts/QImage from stored `_composites` without evaluation. Expose stats; cleanup releases ownership (`window.cache is None`); save uses current raw composite only.
- **Acceptance:** Unaffected branch reused across edits by call count; source reload changes token/clears cache/loads new pixels; frame/source-shape/new graph never stale; graph-replacing actions clear cache and discard stale jobs; active viewer switch updates composite without job; budget respected; cleanup releases cache; save passes raw active composite.
- **Compatibility:** Transparent cache; no settings change; existing tests after async seam update.
- **Test targets:** window owns/passes cache; branch reuse counts; refresh/source reload token+clear+new image; frame/shape invalidation; graph-replacing action matrix; active viewer selection no job; save raw composite; cleanup releases ownership; stats ≤ budget.
- **Risk:** Changing path while job runs requires both generation and source token checks; clear existing cache object rather than replacing to preserve shared references.

### WP5-7 — Document asynchronous evaluation, caching, lazy Switch, and mute (WP5)
- **WP/deps:** WP5; `WP5-1`–`WP5-6`. Files: `docs/compositor.md` (evaluation lifecycle/generation/cancellation limits, per-node memoisation, cache fingerprint/budget/invalidation, Switch laziness/validation, mute bypass rules/warnings, no proxy mode); `TASK_STATE.md` (WP5 log).
- **Change:** Document worker model, snapshot/generation tokens, cancellation granularity, cache schema/budget/invalidation, parameter-aware Switch validation, muted-node rules, teardown/test seam, and that Draft proxy preview is deferred. Record WP5 exit verification and cooperative-cancellation caveat.
- **Acceptance:** Docs match constants/behaviour; WP5 exit tests pass; no stale claim that memoisation is per socket or that unselected Switch sockets are required.
- **Test targets:** doc review; run WP5 tests + full compositor suites offscreen with teardown guard.
- **Risk:** Keep async test documentation accurate; note no wall-clock guarantees.

---

## WP6 — Portable graphs, reusable effects, and built-in looks

### WP6-1 — Finalise graph schema v3 with optional metadata and split strict/tolerant readers
- **WP/deps:** WP6; `WP5-4` (muted field). Files: `fractalchemy/compositor/graph.py` (`GraphNode`, `CompositorGraph`, `to_dict`/`from_dict`, `copy`, `validate`, new `parse_graph_strict`); `fractalchemy/compositor/document.py` (metadata preserved through replace/copy/undo); `fractalchemy/compositor/__init__.py`.
- **Change:** Move `CompositorGraph.to_dict` to `"version": 3` with exact keys: top-level `{"version": 3, "counter": int, "title": str, "nodes": [...], "links": [...]}`; each node `{"id","kind","x","y","params","title","muted"}`; links `{"source","target","source_socket","target_socket"}`. Keep on-disk node key `"title"` (dataclass field `title_override`) and accept `"title_override"` only as a tolerant read alias (`title` wins when both present). Add `CompositorGraph.title` default `""`, copied/preserved through `to_dict`/`copy`/replace. Tolerant `from_dict` accepts v1/v2/v3, ignores unknown extras, skips malformed node/link entries as today, coerces non-string title/alias to `""`, defaults missing title/muted, and is used for QSettings/presets/undo/copy. Add `parse_graph_strict(data_or_json)` for imports/effects/embedded graphs: requires exactly the five top-level keys incl string `title`, integer `version == 3`, non-negative int `counter`, exact node keys with unique non-empty ids/known kinds/finite coordinates/valid params (missing declared params filled from defaults; unknown/invalid/out-of-range rejected; bool rejected for numeric)/string `title`/bool `muted`, exact link keys with existing compatible endpoints and no self-link/cycle/duplicate target socket; connectivity is not checked; raises `ValueError` without partial graph or skips.
- **Acceptance:** v3 round-trip preserves all fields; tolerant reader loads v1/v2, skips malformed entries, coerces title; strict reader accepts valid v3 and rejects each malformed/extra/missing/alias case; copy/undo/QSettings/presets stay tolerant; existing schema-version assertion updated to 3.
- **Compatibility:** Additive v3; v1/v2 readers retained; existing schema-version-2 assertion (`tests/test_compositor_typed.py:282`) updated here per `WP8-3` ledger; unknown extra fields tolerated only by tolerant reader.
- **Test targets:** exact v3 shape/full roundtrip; tolerant title/alias/defaults/v1-v2/malformed skip; strict accept/reject matrix incl. params/links/cycles/no partial graph; document undo/redo/replace metadata; QSettings/presets/undo bypass strict; schema version update.
- **Risk:** Do not route `copy()`/undo/QSettings through strict reader; keep node key `"title"` on disk and strict connectivity separate.

### WP6-2 — Embed machine-readable graph JSON in PNG, EXR and SVG and read it back
- **WP/deps:** WP6; `WP6-1`, `WP1-3`/`WP1-4`. Files: `fractalchemy/render/output.py` (`SaveOptions.graph_json: str = ""`, `save_image`/`save_linear_image` forwarding, `_write_png`/`_write_svg`/`_write_exr_image`, new `read_embedded_graph_json`); `fractalchemy/render/png_tiff.py` (`png_bytes`/`write_png` optional graph_json chunk); `fractalchemy/render/exr.py` (existing attributes); `fractalchemy/compositor/io.py` (`read_embedded_graph` strict validation); `fractalchemy/ui/compositor/save_dialog.py` (`save_composite` passes `json.dumps(graph.to_dict(), sort_keys=True, ensure_ascii=True)`); tests.
- **Change:** Pin metadata matrix: PNG writes an additional Latin-1-safe `tEXt` chunk keyword exactly `fractalchemy_graph` (ASCII, ≤79 bytes) with `json.dumps(graph.to_dict(), sort_keys=True, ensure_ascii=True)`; EXR writes attribute exactly `fractalchemy:graph` with the ASCII JSON; SVG writes a second comment immediately after the recipe comment exactly `<!--fractalchemy_graph\n{svg_json}\n-->`, where `svg_json` is ASCII JSON with every `-` escaped as `\u002d` so XML comments never contain `--`. Recipe chunks/attrs/comments and `read_embedded_parameters` first-comment behavior stay unchanged; TIFF/JPEG/WebP/AVIF/HEIF/JXL/BMP are recipe-only and return no graph. `read_embedded_graph_json(path)` returns the raw metadata string whenever present (even malformed) or `None` when absent/unsupported. `SaveOptions.graph_json: str = ""` is additive and forwarded by `save_image`/`save_linear_image`; empty means output bytes unchanged. Pin `save_composite(composite, path, fmt, options, recipe_text, display_transform="srgb", *, graph_json="")`; it embeds `graph_json` in PNG/EXR/SVG on both linear and LDR paths; window `_write` forwards `graph_json=json.dumps(document.graph.to_dict(), sort_keys=True, ensure_ascii=True)`. `compositor.io.read_embedded_graph` parses via `parse_graph_strict` and returns `(None, error_text)` for missing/malformed/unsupported/no embedded graph.
- **Acceptance:** PNG/EXR/SVG roundtrip full v3 graph incl. unicode and title `"--"` with valid XML; recipe still readable and distinct; absent graph_json leaves output byte-identical and returns None/error; recipe-only formats return None/error while recipe preserved; malformed present metadata returned raw by reader and rejected by strict parser; window/direct save_composite embeds graph JSON.
- **Compatibility:** Additive optional metadata; renderer defaults unchanged; EXR attributes/colorspace/alpha contracts from WP1 unchanged; no new container encoding library.
- **Test targets:** SaveOptions default/forward/replace; PNG/EXR/SVG unicode roundtrip; absent byte identity/readers; recipe-only matrix; malformed raw vs strict rejection; recipe first-comment/PNG key unchanged; SVG double-hyphen roundtrip; save_composite direct/window graph_json forwarding.
- **Risk:** Escaping `-` in SVG ASCII JSON and keeping PNG keyword ASCII/Latin-1-safe; do not alter existing recipe reader first-comment behavior.

### WP6-3 — Implement `.fcomp.json` graph export/import with validation and UI actions
- **WP/deps:** WP6; `WP6-1`. Files: `fractalchemy/compositor/io.py` (new `export_graph(path, graph)`/`import_graph(path)` and envelope constants); `fractalchemy/ui/compositor/window.py` (`_build_actions`/menus, new export/import actions, file dialogs, error messages, document replacement); `fractalchemy/ui/compositor/panel.py` only if status needed; `fractalchemy/compositor/__init__.py`; tests.
- **Change:** Define `GRAPH_FORMAT == "fractalchemy-compositor-graph"`, `GRAPH_FORMAT_VERSION == 3`, and exact envelope keys `{"format","version","graph"}` (`version` integer 3; bool/string rejected; `graph == graph.to_dict()`). `export_graph(path, graph)` writes canonical UTF-8 JSON (`sort_keys`, `ensure_ascii`, compact separators, no trailing newline) to a temp file in the destination directory, fsync/closes, and atomically `os.replace`s; it does not call `validate()` or touch Read Image paths; OSError propagates after temp cleanup leaving prior target intact; identical graphs export identical bytes. `import_graph(path)` reads UTF-8, strictly checks exact envelope/types/marker/version, uses `parse_graph_strict` (never tolerant `from_dict`), requires `graph.validate() == []`, and raises `ValueError` naming format/version/graph/validation category; IO errors propagate, nothing mutates. Window actions `window.export_graph_action` `"Export Graph…"` and `window.import_graph_action` `"Import Graph…"` use filter `Compositor graph (*.fcomp.json)`; export appends `.fcomp.json` if absent and sets status starting `"Exported"`; import replaces via `document.replace_graph` (one undo step), persists under current source, triggers normal evaluation, sets status starting `"Imported"`; cancel silent; errors warn once and leave graph/undo/selection/QSettings/evaluation untouched.
- **Acceptance:** Export/import roundtrip preserves every field; deterministic bytes/atomic failure safety; malformed/wrong format/version/invalid-validate rejected without mutation; window import one undo/persist/evaluate; cancel/error safe; existing preset/QSettings behavior unchanged.
- **Compatibility:** Additive file format and actions; QSettings preset semantics unchanged; no direct graph envelope accepted.
- **Test targets:** deterministic envelope/roundtrip; malformed/envelope/version/graph/validation rejection matrix; IO-error atomic cleanup; window import undo/persist/evaluate/status; export extension/cancel/error; presets unchanged.
- **Risk:** Validate before replacing; atomic temp in destination dir; filter/extension exact `.fcomp.json`.

### WP6-4 — Implement the effect fragment structure and core extract/apply operations
- **WP/deps:** WP6; `WP6-1`; `WP5-4` muted serialisation. Files: new `fractalchemy/compositor/effects.py`; `fractalchemy/compositor/graph.py` (helpers for cloning subgraph/fresh ids or use `_new_id`/counter); `fractalchemy/compositor/document.py` (one-step apply method); `fractalchemy/compositor/__init__.py`; tests.
- **Change:** Define `EffectFragment` JSON exact top-level keys `{"format":"fractalchemy-compositor-effect","version":1,"name","title","description","nodes","links"}`; node entries use v3 node keys plus fixed virtual nodes id `"__input__"` kind `"__effect_input__"` (one image output socket `"output"`, title `"Input"`, params `{}`) and id `"__output__"` kind `"__effect_output__"` (one image input socket `"input"`, title `"Output"`, params `{}`); `to_dict`/`from_dict` strict-validate, reject unknown fields/versions/format/kinds, deep-copy. Validation requires exactly one virtual input/output, at least one real node, only known non-Input/Viewer real kinds, unique ids, valid params, known compatible link sockets, acyclic, exactly one link virtual input→real and one real→virtual output, every real node on a path from virtual input to virtual output (disconnected/dangling rejected); muted real nodes and scalar/utility internal nodes allowed. `extract_effect(graph, node_ids, *, name, title=None, description="")` selects real connected nodes; exactly one external link entering and one leaving the selected set (other boundary counts raise ValueError naming count), drops external links, keeps internal links, translates positions by subtracting min x/min y to 0, defaults title=name/description="", validates before return. `apply_effect_to_graph(graph, fragment, link)` validates fragment/link/boundary/result before mutation; clones nodes with fresh ids via graph counter, deep-copies params/title/muted, replaces original link with virtual input→source and sink→original target, removes original link, returns inserted ids in fragment node order; invalid leaves graph unchanged. `document.apply_effect(link, fragment)` wraps one edit/undo step.
- **Acceptance:** Fragment exact schema roundtrip/validation; extract one-in/one-out boundaries and relative positions; apply fresh ids/deep copies/one undo/no mutation on error; repeated apply independent; muted/utility accepted; protected rejected.
- **Compatibility:** New format/API; existing graph semantics unchanged.
- **Test targets:** schema roundtrip/validation mutation matrix; boundary extraction incl. multi-input/invalid boundaries/disconnected; apply fresh ids/positions/links/independence; invalid link/fragment unchanged; document undo/redo/listener; muted/utility evaluation.
- **Risk:** Boundary extraction must reject multi-boundary clearly; cloning deep-copies all mutable fields.

### WP6-5 — Add built-in effects package data and loader
- **WP/deps:** WP6; `WP6-4`. Files: package data `fractalchemy/compositor/builtin_effects/*.fxe.json`; `fractalchemy/compositor/effects.py` (`builtin_effects()`, `_load_builtin_directory`, `load_effect_file`, `save_effect_file`, `ensure_effect_extension`); `fractalchemy/compositor/__init__.py`; tests. No packaging manifest is added or assumed.
- **Change:** Add at least 4 validated built-in effect JSON files under `fractalchemy/compositor/builtin_effects/` loaded via `importlib.resources.files("fractalchemy.compositor").joinpath("builtin_effects")` (no cwd dependency, no packaging manifest assumed, no writes). `builtin_effects() -> tuple[EffectFragment, ...]` returns fresh validating fragments in sorted filename order with nonempty unique `name`, `title`, `description`. Expose module-internal `_load_builtin_directory(directory) -> tuple[...]` reading every `*.fxe.json` sorted, strictly parsing/validating, and raising `ValueError` naming the offending file (empty/corrupt/missing fail loudly; no silent skipping). Expose `load_effect_file(path) -> EffectFragment` (strict UTF-8 JSON/validation; FileNotFoundError/IsADirectoryError/OSError; ValueError names path), `save_effect_file(path, fragment)` (validate first, canonical UTF-8 JSON no trailing newline, atomic temp+os.replace, cleanup on error, no suffix magic), and `ensure_effect_extension(path) -> Path` (unchanged for `.fxe.json`, else appends `.fxe.json` to full name).
- **Acceptance:** Built-ins nonempty/deterministic/sorted/fresh, all validate/apply via existing kinds; loader cwd-independent and fails loudly on corrupt/empty dirs; load/save/extension roundtrip deterministic/atomic/strict; no files written on load/use.
- **Compatibility:** Additive; no changes to presets/QSettings.
- **Test targets:** built-in determinism/population/no writes/freshness; every built-in validates/applies independently; package-resource/corrupt-dir loader; file load/save/extension strict matrix and atomic IO failure; metadata for docs sync.
- **Risk:** No packaging manifest now; use importlib.resources and keep JSON files in package directory; failing loudly avoids half-broken built-ins.

### WP6-6 — Add apply-effect and import-effect UI actions (no save selection yet)
- **WP/deps:** WP6; `WP6-3`–`WP6-5`. Files: `fractalchemy/ui/compositor/canvas.py` (`_context_menu`, `selected_link`/`select_link`); `fractalchemy/ui/compositor/window.py` (`effects_menu`, built-in actions, `import_effect_action`, `apply_effect_fragment`, dialogs/status); `fractalchemy/compositor/document.py` (apply effect one step); tests.
- **Change:** Expose `GraphCanvas.selected_link` property, `canvas.select_link(link) -> bool` (false if not in graph; else selects link, clears node selection, emits `selection_changed(None)` once when changed), node selection clearing selected_link. Add `window.effects_menu` (`QMenu` in menu bar with one QAction per built-in in `builtin_effects()` order: text exactly fragment `title`, `data()` == fragment `name`, separator, then `window.import_effect_action` text `"Import Effect…"`); window built-in actions and Import Effect enabled iff `canvas.selected_link is not None`. Canvas context menu includes `"Effects"` submenu with same built-ins + `"Import Effect…"` and same enable rule; existing cut/rewire actions remain; no Save Selection as Effect until WP7-8. Add `window.apply_effect_fragment(fragment) -> list[str] | None`: no link → status `"Select a wire to apply an effect"`, return None, no dialogs/mutation; else validate/apply via `document.apply_effect` (core validation first), success selects inserted ids via `canvas.set_selection(inserted)` (primary last), status starts `"Applied"`, returns ids, persists/evaluates via document listener; errors leave graph/undo/redo/counter/selection/link/QSettings/eval unchanged, call `QMessageBox.warning` once with reason, status contains reason, return None. Import Effect opens `QFileDialog.getOpenFileName` filter `Effect files (*.fxe.json)`, loads via `load_effect_file`, then applies; cancel silent.
- **Acceptance:** Apply built-in/imported effect to selected wire splices with fresh ids in one undo step, selects inserted nodes, persists, re-evaluates; disabled/no-wire actions no-op with status; malformed/scalar/incompatible/cyclic errors warn once and change nothing; no save-selection action yet; existing canvas tests pass.
- **Compatibility:** Additive UI; presets unchanged; no single-selection effect-saving subset exists (avoids churn).
- **Test targets:** selected_link/select_link/context menu actions/labels/enablement; apply built-in one undo/persist/select/eval; imported valid/invalid/cancel; no-wire/disabled no-op and Input→Viewer valid target; direct core error status/no mutation; existing canvas tests unchanged.
- **Risk:** Keep action order/text/data exact; existing `_selected_link` needs stable public accessor; core ready for WP7-8.

### WP6-7 — Recover an embedded graph from a saved image through the UI/API
- **WP/deps:** WP6; `WP6-2`, `WP6-3`. Files: `fractalchemy/compositor/io.py` (`read_embedded_graph`/recover helper); `fractalchemy/ui/compositor/window.py` (menu/action “Recover Graph from Image…”, file dialog, validation, replace graph/undo, status/error); tests.
- **Change:** Add `read_embedded_graph(path) -> tuple[CompositorGraph | None, str | None]` in `io.py`: supported extensions exactly `.png`, `.exr`, `.svg` (case-insensitive); reads the WP6-2 metadata key, absent/empty returns `(None, message containing "no embedded graph")`, present parses JSON via `parse_graph_strict` and requires `validate() == []`; parse/shape/validation errors return `(None, message containing parse/validation detail)`; other formats return `(None, message containing "unsupported" and format)`; missing/unreadable files return `(None, message with path/read error)`; never raises for IO/decode/parse/validation and never consults recipe data. Add `window.recover_graph_action` text `"Recover Graph from Image…"` in Graph/File menu; open dialog filter lists only `*.png *.exr *.svg` (case-insensitive variants acceptable) with caption containing `"Recover Graph"`; cancel silent; failure warns once with returned reason and leaves graph/undo/redo/selection/counter/QSettings/evaluation unchanged; success replaces via `document.replace_graph(graph)` (one undo step), persists under current source, triggers normal evaluation, status starts `"Recovered"`. Recovery is explicit-only; normal `open_with_path` never reads embedded graphs or auto-recovers.
- **Acceptance:** PNG/EXR/SVG saved by compositor recover equivalent v3 graph incl. muted/title/counter/positions/links/params; malformed/absent/recipe-only/unsupported return clear errors and change nothing; explicit action one undo/persist/evaluate; normal source open untouched; no recipe fallback.
- **Compatibility:** Additive action; normal open-with-path behavior unchanged; renders open normally.
- **Test targets:** reader supported/missing/malformed/unsupported/no-recipe-fallback; window recover action text/filter/caption/cancel/error/warning/status/undo/persist; recovered metadata roundtrip/evaluation/undo; no auto recovery on open_with_path; no leaks.
- **Risk:** Explicit recovery only and filter restricted to supported extensions; never parse recipe text as graph.

### WP6-8 — Document schema v3, metadata, export/import/effects, and update TASK_STATE (WP6)
- **WP/deps:** WP6; `WP6-1`–`WP6-7`. Files: `docs/compositor.md` (schema v3/migration, `.fcomp.json` export/import, embedded graph JSON support matrix/keys, effect fragment format/validation/virtual I/O, built-in effects/workflow, presets vs graphs, recovery from image); `TASK_STATE.md` (WP6 log); `README.md` if feature summary needed.
- **Change:** Document schema v3 fields/defaults (node key `title`), tolerant vs strict readers, QSettings/presets unchanged, `.fcomp.json` envelope and validation behavior, exact PNG/EXR/SVG metadata keys/matrix and recipe-only formats, effect fragment structure/validation/apply semantics (fresh ids, one undo step, virtual I/O), built-in effects list/how copied, and explicit embedded graph recovery UI (Save Selection as Effect arrives in WP7-8). Record WP6 exit criteria verification.
- **Acceptance:** Docs match implemented formats/keys/actions/support matrix; WP6 exit tests pass (export/import round-trip, embedded recovery for supported formats, fragment apply one step/fresh ids, built-ins validate/apply, malformed imports no change).
- **Test targets:** doc review; run WP6 tests + existing compositor/preset/render-writer suites.
- **Risk:** Keep metadata support matrix honest rather than claiming every format; note packaging of built-ins.

---

## WP7 — Inspect viewer and editor conveniences

### WP7-1 — Add the shared display-transform selector and wire viewer/LDR export
- **WP/deps:** WP7; `WP1-5` (registry wiring already in preview/save), `WP5-5` raw result storage. Files: `fractalchemy/ui/compositor/window.py` (`_build_actions`/layout/menus, `_load_settings`, `save_state`, `_apply_result`, display update helper, `_write`, `_show_facts`); `fractalchemy/ui/compositor/panel.py` (facts label if needed); `fractalchemy/compositor/io.py` helpers existing from WP1.
- **Change:** Add the visible display-transform selector (menu/combo) populated from `colour.display_transform_ids()` (initial only “Standard sRGB”), reflecting the persisted setting loaded and already wired to preview + LDR save in `WP1-5`. Changing it saves via `save_display_transform`, updates all canvas previews and the inspect viewer (when present) from stored raw arrays (`_composites`/source) using the shared re-render helper, with no graph evaluation; subsequent LDR saves use the new transform via `save_composite`. EXR remains scene-linear unaffected. New results/active-viewer switches display with the current transform. Update facts/status if useful.
- **Acceptance:** Selector exposes registry entries/default; changing selection changes displayed viewer QImages and LDR save output consistently; raw evaluated images/cache unchanged; no evaluation call occurs on transform change (monkeypatch evaluate/GraphEvaluator to fail if called); setting persists across window close/reopen; unknown persisted id falls back; EXR unaffected.
- **Compatibility:** Adds UI; default sRGB preserves look. Settings key from WP1 remains source of truth.
- **Test targets:** selector default/list; change transform updates canvas QImage and inspect view from same raw array without graph evaluation; LDR save pixel values reflect selected transform (use test registry hook/monkeypatch); EXR values unchanged; persistence round-trip; async result applied with current transform; no timers/threads left.
- **Risk:** Only sRGB ships now; tests for alternative transform should monkeypatch registry or use a private test entry without exposing unfinished filmic options. Keep display conversion off worker threads/UI-safe (raw arrays to QImage).

### WP7-2 — Build the dedicated inspect viewer widget (fit/100%, pan, channels, checker, A/B)
- **WP/deps:** WP7; `WP1-2`/`WP1-5`, `WP5-5` raw result data. Files: new `fractalchemy/ui/compositor/inspect.py`; `fractalchemy/ui/compositor/window.py` only if constants; theme roles; tests.
- **Change:** Create a standalone widget displaying supplied raw linear straight-alpha float images. Implement Fit and 100% zoom/pan, channel selector `RGB/R/G/B/A/Luma`, checkerboard behind alpha, and A/B toggle with pinned semantics: **A = loaded source Input image, B = active evaluated Output composite**, each fit independently to viewport (preserving own aspect) and displayed via selected transform. Luma for display is Rec.709 luminance computed on linear RGB then passed through display transform; alpha mode shows alpha as grayscale. Handle differing A/B dimensions, None/empty state, active viewer changes. All interactions mutate local state/repaint only and never call/import evaluator or start timers/jobs. Cache converted display QImage(s) keyed by `(raw array identity/version, transform id)` so repaint doesn't reconvert; expose nearest-pixel coordinate mapping for readout/tests.
- **Acceptance:** Offscreen widget renders synthetic raw images in Fit/100% and pan changes region; channels/checker/alpha pixels assertions; A/B switches source/Output without any evaluation; differing sizes and None safe; theme repaint no errors; no timers/QThreads; conversion cached (count/spy proves repeated paint does not rebuild QImage).
- **Compatibility:** New widget; canvas compact previews unchanged.
- **Test targets:** geometry mapping fit/100/pan, channel/luma/checker pixel arrays, A/B source vs output with different dims, no eval calls, cache reuse spy, None/empty, theme switch, no timers.
- **Risk:** Define luma/checker constants in one place; keep conversion off mouse-move/repaint except cache miss. Respect HiDPI by testing widget coordinates/nearest mapping explicitly.

### WP7-3 — Add inspect pixel readout with linear and display values
- **WP/deps:** WP7; `WP7-2`. Files: `fractalchemy/ui/compositor/inspect.py` (hover mapping, readout formatting, optional signals); `fractalchemy/compositor/colour.py` display conversion; tests.
- **Change:** Use `WP7-2`'s nearest-pixel mapping (`floor` of mapped coordinates; out-of-bounds indicator) under fit/100%/pan, handling image bounds and HiDPI widget coordinates. On hover show coordinates and raw linear RGBA (full HDR precision, not clipped/quantised), display-converted RGBA through selected transform, and luma or selected channel; A/B labels which side (A source / B output) is sampled. If images/transform update while hovering, refresh from current raw array. Expose testable accessors/signals for readout text/coordinates; never call evaluator.
- **Acceptance:** Hover/readout maps known widget points to expected image pixels under fit and 100% and pan; linear values match raw array (including >1.0) and display values match selected transform; alpha/channel/checker state doesn’t alter readout; out-of-bounds clear; no evaluation calls; no timers/threads.
- **Compatibility:** Additive; expose readout text/accessor for UI/test.
- **Test targets:** HDR/alpha readout at center/corner/pan/fit; nearest-pixel rounding; linear >1 preserved; display values match selected transform; Luma/channel/alpha modes; A/B side labels; outside bounds; HiDPI mapping; no evaluation count.
- **Risk:** Qt coordinate rounding/subpixel zoom; define nearest-pixel rule and test both zoom modes. Ensure linear readout not mistakenly quantised/clipped by display path.

### WP7-4 — Integrate the inspect viewer into the compositor window without a second evaluation
- **WP/deps:** WP7; `WP7-1`, `WP7-2`, `WP7-3`, `WP5-5`. Files: `fractalchemy/ui/compositor/window.py` (View action/toolbar, non-modal child dialog/viewer ownership, raw data updates from `_apply_result`/source load/active viewer selection, transform selection, close/hide cleanup); tests.
- **Change:** Add checkable `window.inspect_action` (`QAction` text exactly `"Inspect Viewer"` in View menu/toolbar) and a non-modal child `window.inspect_dialog` (`QDialog`, parent `window`, `Qt.Window` flag) created on first show; its child `InspectViewer` is `window.inspect_viewer` (None until first show). `window.show_inspect_viewer()` creates/shows/raises the dialog, updates images/transform, and checks the action; `window.hide_inspect_viewer()` hides/unchecks; triggering the action toggles. Dialog close/hide unchecks the action without deleting the viewer. Closing/hiding the compositor window hides/closes the dialog before parented early-return cleanup so no orphan top-level window remains. Route A = raw loaded source Input held by the window (None before source); B = `window._composites[active_id]` for the active viewer (None if unwired/absent), defaulting the viewer to side `"B"`. Updates occur on source load/clear, active viewer change, display transform change (push `set_display_transform`), applied result, undo/redo, graph recovery/import, and reset, always from stored raw arrays without calling evaluator/`_job_runner` or advancing generation. Show empty state safely when no source/active viewer/unwired. Inspect interactions never trigger evaluation/timers, graph edits, undo entries, or persistence writes.
- **Acceptance:** Opening inspect viewer shows active output; selecting another Output/display transform/async result/source/undo updates it from stored raw data with zero extra evaluation calls or timer starts; A/B source/output raw routing and differing dimensions correct; no composite shows empty state; closing/hiding compositor cleans the child with no orphan/leaks; existing window tests and layout pass.
- **Compatibility:** Additive dialog UI; canvas previews and properties selection unchanged; no graph/persistence impact.
- **Test targets:** action/dialog/viewer lifecycle and toggle; raw A/B routing from source/`_composites`; active viewer/transform/result/undo/source/import/reset updates without eval; no-composite/unwired safe; interactions no eval/timer/graph/undo edits; top-level close and parented hide cleanup with no orphan/leak; existing window tests.
- **Risk:** Keep raw arrays alive/copies safe from cache mutation and use stored `_composites`/source, never the display QImage `self.composite`; parent the dialog to the window and clean it before the parented-hide early return without breaking normal source re-open.

### WP7-5 — Add canvas multi-selection with one-step drag and delete
- **WP/deps:** WP7; `WP3`/`WP4` document basics; WP5 mute later. Files: `fractalchemy/ui/compositor/canvas.py` (`__init__`, `selected`/`select`/`clear_selection`/`selected_ids`/`selected_nodes`/`set_selection`, selection-aware mouse/key handling, `delete_selected`, `duplicate_selected`, painting selection, `_finish_node_drag`, `_context_menu`, signals); `fractalchemy/compositor/document.py` (`move_nodes`, `remove_nodes`); `fractalchemy/ui/compositor/window.py` selection handling/properties; tests.
- **Change:** Extend selection to an ordered oldest→newest id list with primary last, while preserving `.selected`/`.select()` compatibility. Pin `selected_ids()`, `selected_nodes()`, and `set_selection(ids, primary=None)` (dedupe preserving order; `ValueError` for unknown ids or primary not in ids; provided primary moves last; emit `selection_changed(primary)` once per user/document operation, including transition to empty). `.selected` equals primary/last or None; `.select(node_id)` keeps single-selection API and clears `selected_link`; node selection clears selected link. Implement Ctrl-click append/remove, Shift-click append/promote, plain click on member promotes primary, blank click clears. Add document batch APIs `move_nodes(mapping)` (absolute finite coords, one `_apply`, skip unknown, ValueError on non-finite with no mutation, no-op returns False) and `remove_nodes(ids)` (unique existing input order, skip unknown, never remove `input`, keep at least the last viewer, remove touching links, return removed ids, one undo step/no-op none). Multi-drag computes one delta and calls `move_nodes` once on release; no movement records no history. Multi-delete uses `remove_nodes` and reports skipped protected Input/last Output status; all-protected records nothing. Pin duplicate policy: `duplicate_selected()` duplicates **only the primary** node (+32,+32, no links) using existing document behavior and selects the duplicate as sole selection. Prune selection after delete/undo/redo/graph replacement/source switch to surviving ids preserving order, primary last or None, emitting once only on change. Preserve single-node APIs/tests.
- **Acceptance:** Ctrl/shift/plain/blank selection and ordering match the pinned matrix; `set_selection` validation/emission exact; batch drag/delete one undo and redo restore/no-op semantics exact; at least one viewer remains; protected skipped with status; selection pruning/primary emits once when changed; duplicate primary-only; existing tests pass.
- **Compatibility:** `.selected` primary property retained; additive ordered-selection/batch APIs; document multi-select gestures/shortcuts.
- **Test targets:** selection modifier matrix and signal emission; move/remove batch APIs incl. no-op, unknown, non-finite, protected/viewers, link cleanup, undo/redo; multi-drag relative positions; primary pruning after delete/undo/redo/replace; duplicate primary-only; selection paint with collapsed nodes; existing single-node/canvas tests unchanged.
- **Risk:** Avoid per-node `document.move_node` loops creating nested/partial history; use batch APIs or one gesture with tested semantics. Selection primary changes can affect properties tests; retain single-node behavior.

### WP7-6 — Add mute/bypass UI, shortcut/context action, and visual state
- **WP/deps:** WP7; `WP5-4` `GraphNode.muted`, `WP7-5` multi-selection. Files: `fractalchemy/ui/compositor/canvas.py` (keyPress/context menu, `selected_ids`, `painter_state`, paint signal/update); `fractalchemy/ui/compositor/nodes.py` node muted painting (dimmed/muted style/badge using theme roles); `fractalchemy/ui/compositor/window.py` (`mute_selected_action`, shared mute-selection method, refresh); `fractalchemy/compositor/document.py` (`set_muted_many`); tests.
- **Change:** Add `document.set_muted_many(ids, muted) -> list[str]`: changes existing eligible non-protected (`kind not in {"input","viewer"}`) nodes whose state differs from `muted`, unique input order, returns changed ids, one `_apply` step/listener when nonempty, `[]`/no history for no-op or protected-only, primary selection untouched; retain `set_muted`/`toggle_muted`. Add `window.mute_selected_action`: text exactly `"Mute"` when at least one selected eligible node is unmuted else `"Unmute"`; enabled iff at least one selected eligible node exists; disabled for no selection/protected-only. Trigger computes target from action text (`True` for Mute, else False), calls `set_muted_many(eligible_ids, target)`, sets status warning naming skipped protected nodes if any, and relies on document listener for persistence/evaluation. Canvas context menu includes same text/enabled action; canvas `keyPressEvent` handles bare `Key_M` only when canvas has focus via the same method; install no window-level `M` shortcut so text editors keep typing `M`. Allow non-spliceable kinds to mute (core emits warning diagnostic); skip protected Input/Viewer. Selection/primary remain unchanged. Add `GraphCanvas.painter_state(node_id) -> dict` with exact keys `{"selected": bool, "muted": bool, "dimmed": bool, "collapsed": bool}` and `dimmed == muted`; paint muted nodes distinctly using theme roles, selectable/draggable including collapsed header. Undo/redo restores state/evaluation; muted stays in cache fingerprint.
- **Acceptance:** `set_muted_many` order/filtering/return/one undo/no-op exact; `mute_selected_action` text/enablement/targeting and canvas-focused `M` exact with no window shortcut; protected skip/status; non-spliceable warning; `painter_state` exact and muted/collapsed paint/select/drag safe in light/dark; persistence/evaluation/undo/cache invalidation correct; existing canvas tests pass.
- **Compatibility:** Additive editor action/API; core mute semantics from WP5-4 unchanged.
- **Test targets:** batch mute order/filter/one undo/no-op/protected; focused `M`/action/context text and mixed selection; generator warning; protected-only disabled/no undo; `painter_state` exact keys, collapsed/select/drag/theme; window action persistence/evaluation/undo/cache; existing collapse/drag/paint tests.
- **Risk:** Keep `M` on canvas only to avoid stealing text input; theme palette contrast for muted nodes remains readable; test queryable painter state rather than brittle pixels.

### WP7-7 — Implement copy/paste of selected nodes with internal links
- **WP/deps:** WP7; `WP7-5`. Files: new `fractalchemy/compositor/clipboard.py` for Qt-free subgraph payload serialisation/parsing; `fractalchemy/compositor/document.py` (`paste_nodes` one undo step); `fractalchemy/ui/compositor/canvas.py` (canvas-focused Copy/Paste/context menu, MIME/text clipboard, selection update/status); tests.
- **Change:** Pin Qt-free core: `selection_payload(graph, node_ids) -> dict | None` filters existing ids in requested order excluding `input`/`viewer`/unknown; returns `None` if none remain; payload top-level keys exactly `{"version":1,"nodes":[...],"links":[...]}`; node entries exact keys `id,kind,x,y,params,title,muted` deep-copied (`title` = stored `title_override`); links only when both endpoints included, graph order, exact keys `source,source_socket,target,target_socket`; external links dropped. `serialize_payload(payload)` validates then canonical JSON (`sort_keys=True, ensure_ascii=True, separators=(",",":")`, no trailing newline). `parse_selection_payload(text)` strips one leading `FRACTALCHEMY_COMPOSITOR_NODES:v1\n`, JSON-parses, strictly validates, deep-copies/normalizes; rejects malformed/missing/extra fields, wrong version (bool/string rejected), duplicate/empty ids, unknown/protected kinds, invalid/non-finite coords, unknown/out-of-range params (missing declared params filled from defaults), unknown/incompatible sockets, dangling/self/cyclic links, duplicate target sockets; empty exact payload valid/normalizes empty; always `ValueError` without mutation. `document.paste_nodes(payload, offset=(32.0,32.0)) -> list[str]` validates first; empty returns `[]` no history; otherwise fresh ids via graph counter/id generator, deep-copies params/title/muted, applies offset, remaps internal links, inserts nodes/links in one `_apply`, returns fresh ids in node-list order, updates counter. UI: canvas handles standard Copy/Paste in `keyPressEvent` only when focused (no window-level Ctrl+C/V actions); copy excludes protected, writes MIME `application/x-fractalchemy-compositor-nodes+json` UTF-8 bytes and plain text prefix + JSON to system clipboard, resets per-copy paste counter to 0, sets status; paste prefers MIME UTF-8 bytes else text requiring exact prefix (unmarked ignored/status), parses via `parse_selection_payload`, increments paste counter `n` (1-based, resets on copy), calls `paste_nodes(payload, offset=(32.0*n,32.0*n))`, selects pasted ids via `canvas.set_selection(new_ids)` (primary last); malformed/unknown-version/protected/cycle clipboard caught/reported with status and no graph/undo/clipboard change. Context menu includes Copy/Paste actions using selection/clipboard state. Standard window shortcuts (`Shift+A`, `Ctrl+Z/Y`, `Ctrl+S`, `Delete`) and canvas Delete/`M` remain unaffected. Tests save and restore system clipboard in `finally`.
- **Acceptance:** Payload exact keys/order/internal-only links/deep copies/determinism; parser strict accept/reject matrix and empty payload; paste fresh ids/offset/counter/deep copy/one undo/redo/no mutation; canvas copy/paste MIME/text/prefix/focus/repeated offsets (+32 then +64 relative original) and selection exact; malformed/protected/cycle no mutation/status; clipboard restored; existing shortcut/context-menu/canvas tests pass.
- **Compatibility:** Additive editor feature; `.fcomp.json`/effects unaffected; `.fxe.json` and clipboard payloads independent.
- **Test targets:** payload roundtrip/internal links/external drop/deep copy; strict parser rejection matrix incl. missing fields/params defaults; paste fresh ids/detach/links/one undo; canvas Ctrl+C/V MIME/text/prefix/focus/repeated offsets and window shortcut precedence; clipboard restore; protected exclusion; malformed/no-op status.
- **Risk:** Always allocate fresh ids via graph counter and deep-copy mutable params; keep paste counter per-copy so repeated paste uses `32*n`; system clipboard ownership across offscreen tests uses `QApplication` instance fixture with `try/finally` restore.

### WP7-8 — Add Save Selection as Effect using multi-selection
- **WP/deps:** WP7; `WP6-4` effect core, `WP6-6` effect UI, `WP7-5` multi-selection. Files: `fractalchemy/ui/compositor/canvas.py`/`window.py` (`save_selection_effect_action` in Graph/File and context menus, `window.save_selection_as_effect()`, enablement/status; apply-effect select inserted); tests.
- **Change:** Add the single Save Selection as Effect UI path now that selection is ordered: `window.save_selection_effect_action` text exactly `"Save Selection as Effect…"`, no keyboard shortcut; canvas context menu has action with same text; both enabled iff `canvas.selected_ids()` is nonempty (including protected-only, which then fails validation) and refresh on selection/document changes. Trigger/shared `window.save_selection_as_effect()` flow in pinned order: (1) empty selection → status `"Select one or more nodes"`, no dialogs/writes; (2) validate/extract **before dialogs** via `extract_effect(graph, ids, name="effect")`; invalid/protected/disconnected/zero/multiple-boundary → `QMessageBox.warning` once with reason, status with reason, no dialogs/file/mutation; (3) prompt name via `QInputDialog.getText(..., "Effect name", ...)`; cancel/blank → silent no-op; trimmed name becomes fragment `name` and `title` (description stays extract default empty); (4) revalidate fragment; (5) prompt path via `QFileDialog.getSaveFileName(..., "Effect files (*.fxe.json)")`; cancel silent no-op; normalize via `ensure_effect_extension`; (6) `save_effect_file`; OSError warns once and leaves graph untouched; success status starts `"Saved effect"`, writes only chosen file, no undo/graph/selection change, no evaluation. Applying effects continues selecting inserted ids via `set_selection(inserted)` (primary last); update WP6-6 no-save-selection assertion to expect this action.
- **Acceptance:** Action text/enablement/no-shortcut and context/menu presence exact; extraction/validation precedes name/path dialogs; cancel/blank silent; valid multi-node/single-node selection saves a validating `.fxe.json` with normalized extension and no graph/undo/selection mutation; invalid boundaries/protected/disconnected warn once with no dialogs/file/mutation; saved effect loads/applies in one undo with fresh ids and re-evaluated; existing tests pass; no thread/timer leaks.
- **Compatibility:** Additive action; presets/old behaviour unchanged; WP6-6 absence assertion intentionally updated here.
- **Test targets:** action availability/cancel/blank/no-shortcut and WP6-6 assertion update; multi-node save→load→validate→apply one undo; single-node valid; invalid protected/disconnected/zero/two-boundary selection no dialogs/file/mutation; saved effect apply selects inserted ids/persists/undo/redo; no leaks.
- **Risk:** Keep validation before any dialogs; preserve selection unchanged on save; core boundary extraction remains one-in/one-out and errors are clear.

### WP7-9 — Document inspect viewer, display transform, and editor conveniences (WP7)
- **WP/deps:** WP7; `WP7-1`–`WP7-8`. Files: `docs/compositor.md` (inspect viewer controls fit/100%/pan/channels/checker/A-B/pixel readout with linear+display values, shared persisted display transform and save behavior, multi-selection/mute/copy-paste shortcuts and one-undo-step rules, effect-from-selection workflow); `TASK_STATE.md` (WP7 log); `README.md` if controls highlighted.
- **Change:** Document UI controls, keyboard/mouse shortcuts, display transform setting/key, A/B semantics, readout formulas/precision, selection/mute/paste rules and limitations (disallowed protected kinds, effect boundary requirement), and confirm viewer interactions never trigger evaluation. Record WP7 exit verification.
- **Acceptance:** Docs match implemented controls/shortcuts/settings; WP7 exit tests pass (zoom/pan/channels/checker/A-B/readout offscreen with no extra eval; transform updates viewer+LDR save and persists; mute/copy-paste/multi-select valid + one undo per gesture).
- **Test targets:** doc review; run WP7 UI/offscreen tests + full compositor suites with teardown thread/timer checks.
- **Risk:** Keep shortcut list consistent with actual Qt bindings; note platform differences (Ctrl vs Cmd on macOS via standard Qt shortcuts).

---

## WP8 — Verification, documentation, and migration notes

### WP8-1 — Consolidate verification fixtures and the no-thread/no-timer guard
- **WP/deps:** WP8; guard introduced in `WP5-5`, all prior WPs. Files: `tests/conftest.py` (verify/retain existing `QT_QPA_PLATFORM=offscreen` and polling helper; add deterministic async wait/leak assertion helper if not in WP5), `tests/test_compositor*.py`, `tests/test_final_render.py`, writer tests. Note offscreen setup already exists at `tests/conftest.py:6`; do not duplicate it.
- **Change:** Retain offscreen configuration and add/consolidate a fixture assertion that after every compositor window test—and specifically after parented-window hide and top-level close—no compositor-owned QThreads/pool tasks/debounce timers remain active, and the deterministic `WP5-5` wait seam is used (no `sleep`). Document any new pytest marker in `pytest.ini`. Retain deterministic call-count/cache-reuse/lazy-Switch tests as the performance evidence (no wall-clock benchmark harness; no `benchmarks/` directory is invented). Run/fix failures across existing and new compositor/UI tests and shared writer/renderer regression tests unchanged.
- **Acceptance:** Full relevant suites pass offscreen; async tests deterministic without sleeps; leak guard covers hidden parented windows and top-level close; call-count tests stable; no renderer output changes; no compositor-owned lingering threads/timers.
- **Compatibility:** Test infrastructure plus cleanup fixes only; no product behaviour beyond close robustness.
- **Test targets:** run `tests/test_compositor.py`, `tests/test_compositor_typed.py`, `tests/test_compositor_window.py`, new WP tests, `tests/test_final_render.py`, writer tests; guard self-test; async/cancellation/stale tests; writer HDR/alpha regressions.
- **Risk:** Thread cleanup order can be order-sensitive; use window-owned worker and deterministic wait. Record exact offscreen command in `TASK_STATE.md`.

### WP8-2 — Final README and `docs/compositor.md` consistency pass
- **WP/deps:** WP8; per-WP docs `WP1-6`, `WP2-8`, `WP3-8`, `WP4-8`, `WP5-7`, `WP6-8`, `WP7-9`. Files: `README.md`; `docs/compositor.md`; `docs/` index if one references compositor; node/parameter tables in docs.
- **Change:** Re-read whole docs against final implementation; update overview, feature list, node table descriptions for changed nodes/parameters (Time offset, Read Image relative paths/diagnostics, EXR linear save, colour param handling, domain/dimension behaviour, mute, effects, inspect viewer, frame control, display transform), storage keys (QSettings per-source graph/presets/display transform/geometry), formats and metadata support matrix, known limitations/deferred items, keyboard/mouse shortcuts, and test instructions. Ensure no stale statements about display-referred EXR, silent read-image fallback, source-switch undo retention, or `frame` context ignoring offset. Add README pointer to the updated compositor docs.
- **Acceptance:** Documentation matches implemented controls/keys/formats/limitations; no contradictions/stale claims; links/anchors valid; WP8 exit documentation criterion satisfied.
- **Test targets:** documentation review checklist against implemented symbols/keys; no automated doc tests expected beyond optional link/text checks.
- **Risk:** Large doc surface; leverage per-WP additions and make one final pass for duplicates/conflicts.

### WP8-3 — Write migration/appearance notes and consolidate the pinned-test update ledger
- **WP/deps:** WP8; `WP1`–`WP7`. Files: `docs/compositor.md` (new “Migration and intentional appearance changes” section); `README.md` pointer; `TASK_STATE.md`; tests listed below updated in their owning tasks (this task verifies none remain stale).
- **Change:** Consolidate explicit notes: (a) alpha-correct filters/resampling/compositing and pinned six-mode Porter-Duff/blend changes, premultiplied RGBA morphology; (b) linear colour params darken display-coded colours (`#808080`→≈0.216, white/black unchanged), `_color_space` remains explicit; (c) compositor EXR now writes scene-linear HDR/float with associated alpha (depth 16=half, others float32; dialog default 32) instead of uint16 display round-trip; LDR uses Standard sRGB registry for preview+save; (d) Time current default 1 → offset default 0, output=frame+offset, UI frame control default 0, `frame` key retained; (e) source switch keeps graph but clears undo/redo; (f) Read Image relative paths resolve against source dir, stored unchanged, missing files are diagnostics; (g) schema v3 exact keys/tolerant vs strict readers, QSettings/presets/render-window hand-offs preserved, `.fcomp.json`/effects/embedded matrix (PNG/EXR/SVG), no proxy path; (h) renderer `save_image`/defaults/dialog unchanged. **Pinned test update ledger (owning task):** `tests/test_compositor.py:171` display sRGB (must still pass or update in WP1-1/WP1-4 deliberately); `tests/test_compositor.py:226` history retention → cleared (`WP4-6`); `tests/test_compositor_typed.py:227` Read Image fallback → diagnostic + transparent (`WP4-2`); `tests/test_compositor_typed.py:282` schema version 2 → 3 (`WP6-1`); `tests/test_compositor_window.py:602-603` 5-arg save_composite monkeypatch (`WP1-4`); switch validation expectations (`WP5-3`); `_evaluate_now` callers (`WP5-5`). No existing test asserts Time defaults; new Time tests are added in `WP4-4`.
- **Acceptance:** Notes cover every intentional change/migration path with exact keys/values; ledger entries verified updated in owning commits; no stale display-EXR/Time-default/Read-Image-fallback/undo-history claims; WP8 exit recorded.
- **Test targets:** documentation review; grep pinned test locations to confirm updated/covered; cross-check D1–D8 and WP exits.
- **Risk:** Keep values/thresholds exact; avoid claiming appearance changes for already-correct opaque paths.

### WP8-4 — Update `TASK_STATE.md` and mark the original plan historical
- **WP/deps:** WP8; WP1–WP7 logs. Files: `TASK_STATE.md` (project state, completed WPs, tests/commands, notable decisions/deviations, historical plan reference); `/home/stan/.opencode/plan/compositor-improvements-plan.md` (status line only, local external file).
- **Change:** Update `TASK_STATE.md` with final compositor programme status, links to task/doc sections, test evidence and any deviations/feasibility follow-ups; always record in repo-versioned `TASK_STATE.md` that the original plan is historical/implemented so the marker does not depend on an uncommitted external file; when the external plan file is present/writable, change only its status line to “historical / implemented” preserving all content. If plan wording needed correction during implementation, record it in `TASK_STATE.md`/docs rather than silently rewriting history.
- **Acceptance:** `TASK_STATE.md` accurately reflects final state/evidence and always contains the historical note; external plan status marked historical when accessible; repo-versioned note exists; conditional test skips only when the external file is absent.
- **Test targets:** documentation/status review; always-run repo historical-note assertions; conditional external-plan marker check.
- **Risk:** Plan file outside repo may not be writable in some environments; the always-run repo note must still pass, and the external marker check skips when absent; do not modify unrelated plan content.

### WP8-5 — Final exit-criteria, code-quality, and regression audit
- **WP/deps:** WP8; all WPs. Files: all touched files review; tests; docs; `TASK_STATE.md` final checklist.
- **Change:** Run the complete relevant suite offscreen (compositor core/typed/window + new WP tests + final render/writer/regression tests), verify every WP1–WP8 exit criterion and D1–D8 decision with concrete test evidence, verify no compositor test leaves QThreads/timers running, check renderer normal path unchanged, verify cache bounds/generation cancellation/no second eval/no second evaluation for inspect/display changes, check docs match controls/storage keys/formats/limitations, review diff for debug leftovers/TODO scope creep/imports/exports (`__all__`), and record final checklist/evidence in `TASK_STATE.md`. Address any failures before declaring programme complete; if a genuine plan blocker remains, report it rather than silently changing scope.
- **Acceptance:** All exit criteria and regression suites pass; no thread/timer leaks; frozen compatibility/migration requirements met; documentation/status updated; final evidence recorded.
- **Test targets:** full test suite subset per WP8-1; manual/offscreen smoke of open→edit→frame→inspect→mute/paste→effect→export/import→save EXR/LDR flows; review of writer/renderer callers untouched; grep check for old coercion/duplicate colour helpers.
- **Risk:** Time-consuming full run; run focused suites during development and full pass here. Watch for environment-specific GUI plugin issues and write down the exact test command (`QT_QPA_PLATFORM=offscreen` etc.) in docs/TASK_STATE.

---

## WP4 progress

* **WP4-1 (`732eff1`) — decode colour parameters to linear at consumption** — `nodes._colour` now delegates to
  the shared `colour.decode_colour_param`, so every colour-parameter consumer receives linear float32 RGBA
  instead of display-coded `/255` values while `parse_colour` / `_normalise_colour` keep the UI and graph
  validation on display-coded `#rrggbb` / `#rrggbbaa` strings. `to_colour` (exported from `nodes` and the
  compositor package) converts an already-linear colour socket value without re-applying a transfer; the colour
  node preserves explicit `#rrggbbaa` alpha, and `drop_shadow` gained a display-coded `color` parameter
  (default `#000000`) that is decoded once into the shadow. `color_space` remains an explicit image conversion
  through the shared transfer helpers and is never automatically inserted or double-applied to parameters.
  `docs/compositor.md` records the intentional mid-tone darkening (`#808080` → linear RGB ≈ `0.2158605`),
  unchanged white/black endpoints, unchanged hex storage/editor round-trip and the socket-value rule.

Tests: `tests/test_compositor_colour.py` gains the four pinned core WP4-1 functions
(`test_colour_node_and_ramp_linearise_display_hex`, `test_all_colour_param_consumers_use_linear_decode`,
`test_colour_consumers_do_not_double_decode_or_display_lookup`,
`test_colour_defaults_and_validation_preserved`) plus a reusable `eval_processor` helper;
`tests/test_compositor_window.py` gains `test_colour_editor_round_trips_display_hex`.

### Verification (WP4-1)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 460 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_colour.py tests/test_compositor_window.py \
    tests/test_compositor_docs.py tests/test_compositor_typed.py tests/test_compositor_domain.py
# 196 passed, 1 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP4-1 acceptance verified: `#808080` is consumed as linear RGB `≈0.2158605`; black/white endpoints stay
exact; `#rrggbbaa` alpha is preserved by the colour node; numeric/socket colour values are not decoded
twice; display-coded storage, validation and the Properties-panel editor round-trip remain unchanged; and
`_color_space` performs one explicit image transfer only.

* **WP4-2 (`a499dea`) — resolve Read Image paths relative to the source and surface load diagnostics** —
  `_read_image` now resolves the stored path parameter without ever rewriting it: `Path(raw).expanduser()`
  is taken as-is when absolute, otherwise relative paths resolve against `Path(context.source_path).parent`
  when a source is loaded, else `Path.cwd()`. An empty path stays transparent zeros with no diagnostic and
  no `load_image` call. Missing, unreadable, directory and decoder failures (`ImageLoadError`, `OSError`,
  `ValueError`) and invalid/empty decoded rasters now record exactly one structured `EvaluationDiagnostic`
  (kind `"read_image"`, severity `error`, fatal, naming node id/title, resolved path and reason with the
  original exception detail) and raise `EvaluationError`: isolated evaluation substitutes transparent
  defaults at the context domain so other branches still render, strict `evaluate` / `evaluate_all` raise.
  Successful loads are cached by resolved path per context (the cache key stays `str(path.resolve())`);
  failures are never negatively cached, so a file created after a failure loads on the next evaluation.
  `docs/compositor.md` records the resolution order, the stored-parameter rule and the diagnostic contract.

Tests: `tests/test_compositor_typed.py` updates the pinned
`test_read_image_node_is_optional_and_degrades_to_transparent` (diagnostic plus transparent output via the
isolated evaluator) and gains `test_read_image_relative_path_resolves_against_source_directory`,
`test_read_image_tilde_and_empty_path_behavior`,
`test_read_image_missing_corrupt_and_unreadable_files_record_diagnostics`,
`test_missing_read_image_file_created_later_is_not_negatively_cached` and
`test_read_image_valid_behaviour_preserved_context_dims`; `tests/test_compositor_window.py` gains
`test_window_shows_read_image_error_in_facts_and_properties_and_browse_keeps_absolute`.

### Verification (WP4-2)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 466 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-2 acceptance verified: relative paths resolve against the source directory (cwd when no source),
absolute paths and `~` work, and the stored parameter is never rewritten; empty paths are transparent with
no diagnostic; missing/corrupt/directory/unreadable/malformed inputs emit one diagnostic and stay
transparent at context dimensions without crashing, while the other viewer branch renders; a file created
after a failure is not negatively cached; one `load_image` call serves one resolved path per job; and the
window shows the message in facts/status/properties while Browse stores the absolute chosen file.

* **WP4-3 (`94fea65`) — wire diagnostics through the evaluator and window UI** — the one shared
  `EvaluationDiagnostic` model (WP3-7) now carries every evaluation failure end to end: Read Image
  load failures (`kind "read_image"`), domain/shape failures and processor exceptions all travel through
  `GraphEvaluator` (strict raises `EvaluationError`; `isolate=True` records once, adds the node to
  `failed_nodes` and substitutes context-domain safe defaults), with no second record type anywhere.
  `evaluate`/`evaluate_all` signatures and strict behaviour are unchanged. The window keeps its
  diagnostics-aware isolated path and now shows a **concise status** — a `"1 diagnostic"` /
  `"N diagnostics"` count followed by each message without its detail line, and cleared entirely when a
  clean evaluation leaves nothing to report — while the Facts panel keeps evaluation diagnostics in their
  own "Diagnostics" group, never merged with the "Validation" group, and Properties shows the selected
  node's diagnostics only. Theme recolour re-displays both groups unchanged. `docs/compositor.md` records
  the status format and the two-group display contract.

Tests: `tests/test_compositor_domain.py` gains
`test_evaluator_transports_diagnostics_for_read_image_invalid_size_and_runtime_exception` (one isolated
job with `read_image`/`shape`/`processor` diagnostics, type-identity check, transparent defaults and
strict `EvaluationError` for each fatal case); `tests/test_compositor_window.py` gains
`test_window_displays_validation_and_diagnostics_as_separate_groups`,
`test_window_status_concise_and_properties_show_selected_node_diagnostic`,
`test_window_theme_recolour_preserves_diagnostics_and_validation`,
`test_unaffected_viewer_preview_remains_after_failure`,
`test_clean_evaluation_clears_previous_diagnostics` and
`test_properties_panel_exposes_diagnostics_api_compatibly`.

### Verification (WP4-3)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 473 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-3 acceptance verified: missing Read Image and shape/processor failures appear as diagnostics with node
id/title in core and UI; valid graphs produce none; multiple diagnostics coexist with a plural status; the
selected node shows only its own diagnostics; validation problems stay a separate labelled group; facts and
status update without crashing (and clear on a clean evaluation); theme recolour preserves both groups; and
the unaffected viewer keeps its exact preview in isolated mode.

* **WP4-4 (`aeb6154`) — make Time nodes use evaluation frame + stored offset (migration-compatible)** —
  `time` now emits `context.frame + offset`: the stored `"frame"` parameter is an offset (missing means 0)
  added to the evaluation frame, removing the old `context.frame or 1` fallback and the
  stored-param-overrides-context quirk. The new-node ParamSpec keeps the serialised key `"frame"` (so saved
  values remain offsets and are never rewritten) with label "Offset", default `0`, step `1`, integer type
  and the unchanged `[0, 100000]` bounds; `NodeKind.param(key)` is a new additive accessor mirroring
  `input`/`output`. Processor arithmetic stays unrestricted (any numeric offset/frame, e.g. `-3` at frame 2
  → `-1.0`); the ParamSpec clamps UI controls only. The recipe renders the retained key (`- Time: frame=0`,
  `- Time: frame=5`, `- Time: frame=7`), `GraphEvaluator` already defaulted the context frame to 0, and
  `evaluate` / `evaluate_all` thread `frame` unchanged. `docs/compositor.md` records the offset semantics.

Tests: `tests/test_compositor.py` gains `test_time_default_params_and_label_are_offset_zero`,
`test_time_emits_context_frame_plus_stored_offset`, `test_time_drives_downstream_output_with_evaluation_frame`,
`test_recipe_shows_time_offset_not_frame_default` and `test_time_domain_shape_follows_context`;
`tests/test_compositor_typed.py` gains `test_saved_v1_v2_graph_frame_key_is_offset` (v1/v2/v3 load keeps
`{"frame": 7}` as an offset, title/extra fields tolerated, serialisation round-trips the key, evaluation at
frame 3 emits 10).

### Verification (WP4-4)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 479 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-4 acceptance verified: offset 5 with frame 10 emits 15; a default node at frame 0 emits 0 (not 1);
negative/non-integer direct arithmetic matches the pinned cases; saved `{"frame": 7}` graphs emit
`evaluation_frame + 7` across v1/v2/v3 with the key never rewritten; recipe lines are exact; the scalar field
follows the context domain even with a resized branch elsewhere; and downstream frame changes respond
through `evaluate` and `evaluate_all`.

* **WP4-5 (`de2ea95`) — add the current-frame control to the window and thread it through evaluation** —
  the toolbar carries a compact `window.frame_spin` (QSpinBox, tooltip exactly "Evaluation frame", minimum 0,
  maximum `config.COMPOSITOR_FRAME_MAX` = 100000, single step 1, default 0) plus the `window.frame` property
  and `set_frame`. The frame is session state — never written to QSettings — and every evaluation request
  now flows through one `_schedule_evaluation()` path that arms the existing debounce timer; `_evaluate`
  passes `frame=self._frame` into the evaluation through a new `_job_runner` seam (default `_run_job`, one
  isolated pass returning `(images, diagnostics, failed_nodes)`), which WP5-5 will swap for a
  window-owned worker. The deterministic `wait_for_evaluation(timeout)` / `evaluate_sync()` seams exist
  under their WP5-5-owned names (no competing seam). A different source path resets the frame/spin to 0
  before evaluating (`_reset_frame` in `open_with_path`); a same-path refresh keeps it; frame changes touch
  neither the graph nor its undo history; `closeEvent` stops the debounce timer so no pending evaluation
  survives the window.

Tests: `tests/test_compositor_window.py` gains `test_window_has_frame_control_default_zero`,
`test_frame_change_passes_frame_to_evaluation_and_updates_time_output` (a `_job_runner` spy records the
`frame` kwarg for both `set_frame` and the spin control; the composite equals standalone
`evaluate(..., frame=n)` within 1e-5 — black at 0, white for n ≥ 1),
`test_frame_change_preserves_graph_and_undo_history`, `test_open_new_source_resets_frame_same_path_refresh_preserves`,
`test_frame_control_no_source_and_close_clean` and `test_frame_is_session_only_and_not_persisted`.

### Verification (WP4-5)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 485 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-5 acceptance verified: the control exists and defaults to 0 with the pinned tooltip/range/step;
setting the frame re-evaluates and changes Time-dependent output; each job receives the matching `frame`
kwarg; graph and undo history are unchanged by frame changes; a new source resets the frame to 0 before
evaluating while a same-path refresh preserves it; no source and close are clean (timer stopped); and the
frame is session-only with no QSettings key written.

* **WP4-6 (`b8ac29d`) — clear undo/redo history when the source image switches** — the contradiction is
  resolved in favour of the D8/plan decision: `CompositorDocument.set_source_path` keeps the current
  graph (and the caller persists it under the new path as before) but now clears `_undo` / `_redo` and any
  pending/active gesture state (`_gesture` / `_gesture_recorded`), notifying listeners once so the
  Undo / Redo actions refresh disabled. Switching to the same path stays an exact-string early-return
  no-op that keeps the history; a switch during an open gesture closes it safely and later edits record
  fresh steps. `set_graph` already resets history (verified consistent); `replace_graph` keeps its
  pinned one-undo-step semantics (a preset load stays undoable). The misleading
  "the same graph, and its undo history, stays" comment and the `open_with_path` docstring are
  corrected. `docs/compositor.md` records the new session semantics.

Pinned tests updated in place (names retained, docstrings reference the ledger):
`tests/test_compositor.py::test_setting_a_new_source_keeps_the_graph_and_its_history` and
`tests/test_compositor_window.py::test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path`.
New tests: `tests/test_compositor.py` gains `test_set_source_path_keeps_graph_and_clears_undo_redo_and_notifies`,
`test_set_source_path_same_path_is_noop_keeps_history`, `test_set_source_path_closes_pending_gesture_safely`
and `test_replace_graph_and_set_graph_also_clear_history`; `tests/test_compositor_window.py` gains
`test_window_source_switch_keeps_setup_disables_undo_and_cannot_restore_old_edits` and
`test_fresh_open_without_keep_graph_still_resets_graph_and_history`.

### Verification (WP4-6)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 491 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-6 acceptance verified: after editing on source A then switching to B with keep_graph, the node setup
remains and persists to B while `can_undo`/`can_redo` are false and undo cannot restore A's edits; the
listener fires exactly once; a same-path switch is an early-return no-op preserving history; a pending
gesture closes safely; `open_with_path(B, keep_graph=False)` loads B's stored graph (or a fresh default),
clears history and resets the frame, leaving A's stored graph unchanged; both pinned test names are
retained with updated assertions and docstring ledger notes.

Next task: **WP4-8** — document colour/frame/source changes and migration notes (WP4).

* **WP4-7 (`d72fbca`) — update Facts/Properties UI for diagnostics, frames, and honest save wording** — the facts
  panel now names the source path in the source block (`set_source` gains a `path` parameter; the load error still
  replaces the whole block), the active Output is always named (`showing <b>Output</b>` even with one viewer), the
  current frame is shown (`Frame N`) and the honest save wording (scene-linear float OpenEXR / display-referred 16-bit
  LDR) is asserted absent of the old stale 16-bit-display save claim. `set_composite` gains a `frame`
  parameter. Selecting another Output refreshes the facts and the status bar (new `_refresh_status` seam, called from
  `_on_selection_changed` and after evaluation) without any evaluation call. Validation and diagnostics remain in
  separate labelled groups. `docs/compositor.md` records the new facts content.

New tests (pinned names, all in `tests/test_compositor_window.py`):
`test_facts_panel_reports_source_path_error_actual_composite_frame_and_separate_groups`,
`test_facts_set_diagnostics_and_properties_diagnostic_display_for_missing_read_image`,
`test_theme_recolour_preserves_facts_diagnostics_and_validation`,
`test_undo_redo_and_evaluate_do_not_lose_or_duplicate_diagnostics` and
`test_multi_viewer_active_label_and_dims_in_facts` (the last spies on `_job_runner` to prove selection switches
facts/status without an evaluation pass).

### Verification (WP4-7)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 496 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-7 acceptance verified: facts report the source path, the composite's actual `W × H`, the always-named active
viewer and the frame (0 then 5 after `set_frame(5)`); a missing source replaces stale facts with the load error;
validation problems and diagnostics appear under distinct "Validation" / "Diagnostics" headings; a missing Read
Image's diagnostic names the relative path, reason, node id and title in facts and Properties (stored param stays
relative) and a healthy selection clears them; theme recolour preserves both groups; undo/redo/evaluate neither
lose nor duplicate diagnostics and node removal clears them while the healthy branch stays previewed; two viewers
of different dimensions update facts and status on selection without an evaluation call.

* **WP4-8 (`9c5d216`) — document colour/frame/source changes and migration notes (WP4)** —
  `docs/compositor.md` gains a **"WP4 changes and migration notes"** section stating each intentional WP4
  change once: colour parameters stored display-coded and linearised at consumption (`#808080` → linear
  `≈0.2159` / about `0.216`; white/black unchanged; nothing rewritten), Read Image relative resolution against
  the source directory with the stored path unchanged and `read_image` diagnostics for missing/corrupt files,
  Time keeping the `"frame"` key as an offset (default 0) emitting `context.frame + offset` with the toolbar
  frame control (default 0, session state, never persisted), source switching keeping the graph but clearing
  undo/redo, and diagnostics visible in status bar / facts ("Diagnostics" separate from "Validation") /
  Properties. The colour paragraph carries the approximate linear values beside `≈0.2158605`, the alpha
  section's dangling "WP4 colour-and-appearance notes" cross-reference now points at the new section, and the
  Files listing describes the docs checks as WP1–WP4. `README.md` adds the colour-linearisation sentence, a
  **Frame and Time** bullet, Read Image resolution/diagnostics wording and the undo-reset note.
  `tests/test_compositor_docs.py` gains `test_wp4_docs_describe_colour_frame_read_image_undo_and_diagnostics`
  and `test_wp4_task_state_log_and_verification` (pinned names; the latter checks the WP4 log, both recorded
  pinned-test updates with original function names retained and the §1.5 ledger rows owned by WP4-2/WP4-6).

### Verification (WP4-8)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_colour.py tests/test_compositor.py \
    tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_compositor_domain.py
# 257 passed, 1 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 498 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-8 acceptance verified: the docs accurately describe every implemented control, key and limitation
(colour linearisation with the `#808080` example, Read Image resolution/stored-unchanged/diagnostics, Time
offset + frame control, source-switch undo rule, diagnostics UI), each intentional appearance change is stated
once with cross-references for WP8-3 to consolidate, and no stale "silent transparent fallback" or "undo
history stays" claims remain; the WP4 exit criteria (linear colour numeric test, missing-file diagnostics with
other output previewable, frame output + Time migration, source-switch undo) are all pinned by the suites above.

Next task: **WP5-1** — add the core snapshot evaluation job, cancellation, and result model.
