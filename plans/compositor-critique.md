# Independent Critique — Compositor Improvements Plan and Task Breakdown

Reviewed:
- `/home/stan/.opencode/plan/compositor-improvements-plan.md`
- `/home/stan/.opencode/plan/compositor-tasks.md`

Against the current tree at `/mnt/newt/CODE/Python/Fractalchemy` (read-only inspection; no repository files modified).

## Verdict

The plan is directionally strong and unusually well grounded in the existing architecture. D1–D8 mostly match real gaps in the current compositor, the additive shared-writer direction in D3 is sound, and the task breakdown correctly identifies many touch points. It is **not ready to execute as written**, however: several task dependencies contradict the stated ordering, a few factual premises are wrong, and several contracts that must be decided before coding are left to implementers.

The most serious issues are: circular dependency between WP1-1 and WP4-1, an impossible EXR depth-default contract in WP1-3/WP1-4, conflicting ownership of the same processors in WP2, a false memoisation premise in WP5, an async test/teardown plan that conflicts with the existing parented-window lifecycle, and a schema field-name/error-policy contradiction in WP6.

---

## Blockers (required fixes before implementation starts)

### B-1 — WP1-1 depends on code from WP4-1; shared colour-helper ownership is circular
**Severity:** blocker  
**Affected:** plan D3, D4, WP1; tasks `WP1-1`, `WP1-2`, `WP1-4`, `WP4-1`, ordering/parallelisation.

**Evidence**
- `WP1-1` says to move “the authoritative sRGB↔linear transfer functions and colour-parameter decoding (added in WP4-1) into a Qt-free module”, and `WP1-1` is a prerequisite for `WP1-2`/`WP1-4`. `WP4-1` alternatively says the linearising helper uses “shared formula from WP1-1”.
- Duplicate sRGB formulas currently exist in `evaluate.py:21-38` (`linear_to_srgb`, `to_display_uint16`), `nodes.py` (`_srgb_to_linear`/`_linear_to_srgb`, used by `_color_space` at `nodes.py:1379-1385`), and `render/exr.py:32-35` (`srgb_to_linear`). `WP4-1`’s consumer audit list does not mention `_color_space`.

**Required fix**
- Make `WP1-1` the sole owner of the compositor transfer functions, `colour.py`, and `decode_colour_param` (or explicitly move only transfer functions to WP1-1 and linear colour-parameter decoding to WP4-1, with no reference to “added in WP4-1” from WP1-1).
- State which module owns display registry conversion (`WP1-2`) versus colour-parameter decode (`WP1-1`/`WP4-1`), and that `nodes._color_space` is either migrated to the shared transfer functions or explicitly exempted as a user-requested colour-space conversion.
- Add `nodes.py` duplicate removal and `_color_space` audit to `WP1-1` or `WP4-1`’s file/test list. Keep `render/exr.py:srgb_to_linear` untouched for renderer compatibility as intended.

### B-2 — WP1-3/WP1-4 EXR depth default is impossible with current `SaveOptions.depth` semantics and conflicts with the dialog
**Severity:** blocker  
**Affected:** plan WP1 exit criteria; tasks `WP1-3`, `WP1-4`; `render/output.py`, `ui/compositor/save_dialog.py`.

**Evidence**
- `WP1-3` says: “select half vs float32 via existing `SaveOptions.depth` semantics (default float32 for this linear path unless caller requests 16-bit half)”, while `WP1-4` says to “ensure default EXR depth offered by the save dialog supports float32 while preserving user depth choice”.
- Current semantics: `SaveOptions.depth` defaults to `8` (`fractalchemy/render/output.py:124-143`), and `_write_exr_image` maps `half=options.depth <= 16` (`output.py:238`). Thus existing `SaveOptions()` means **half**, not float32. For EXR, the save dialog fills `FLOAT_DEPTH_LABELS = {16: "16-bit half float", 32: "32-bit float"}` (`output.py:93`, `save_dialog.py:40-42,108-110`) and `fill_depth_combo` selects index 0, i.e. **16-bit half** by default. `save_dialog.options()` returns `int(self.depth.currentData() or 8)` (`save_dialog.py:121-124`).
- Changing the global `SaveOptions.depth` default would change renderer/writer behavior and violate the “renderer path unchanged” compatibility promise.

**Required fix**
- Specify the exact `SaveOptions` API addition (for example `exr_depth: int | None` or an explicit `save_linear_image(..., half: bool)`/`float32` default that does not overload `depth=8`) and define the mapping for 8/16/32.
- State the dialog default explicitly: either change only the compositor save dialog’s EXR default selection to index for 32 (so new EXR saves default float32), while preserving the user’s explicit 16-bit half choice and existing renderer dialog defaults, or accept half default and change WP1-3 wording. Add a test for `CompositorSaveDialog` EXR default and for `save_linear_image` with 16 vs 32.
- Add acceptance coverage for `SaveOptions()` unchanged on the renderer path and for `depth=8` not silently producing float32/16 ambiguity.

### B-3 — WP2-2/WP2-3/WP2-4 overlap ownership of the same functions, and morphology semantics are unresolved
**Severity:** blocker  
**Affected:** plan D1, WP2; tasks `WP2-1`–`WP2-6`; ordering/parallelisation.

**Evidence**
- `WP2-2` lists `_defocus` and `_bilateral` callers in its file list. `WP2-3` owns `_bilateral` and `_defocus` processors. `WP2-3` also lists `_shift` and `_inverse_transform` “where used by these”, while `WP2-4` owns routing `_sample`/`_shift`/`_inverse_transform` through the shared interpolation helpers.
- `WP2-5` and `WP2-6` both own `_over`/Porter-Duff behavior (`WP2-6` says `Under`/`Over` delegate to `_over`; current `_porter_duff` returns `_over(...)` at `nodes.py:2196-2199`).
- D1 says morphological operations “include alpha in the operation” and `WP2-3` says “morphological ops on premultiplied RGBA, then unpremultiply; define whether morphology applies to colour too”, but current `_morph_alpha` changes **alpha only** and copies RGB unchanged (`nodes.py:2081-2096`). `WP2-3` itself flags the ambiguity as needing critic confirmation.

**Required fix**
- Create one explicit ownership matrix: e.g. `WP2-2` owns only Gaussian/bright-pass/glow/streaks (remove `_bilateral`/`_defocus` from its list); `WP2-4` lands shared sample/shift helpers **before** `WP2-3` uses them; `WP2-3` calls those helpers but does not redefine them; `WP2-5` owns blend/mix maths including `_over`; `WP2-6` implements only the declared Porter-Duff modes and delegates common compositing to `WP2-5` helpers. Update parallelisation notes accordingly.
- Decide and write the morphology contract now. Given D1’s wording, the defensible contract is premultiplied RGBA morphological filtering followed by safe unpremultiply, with documented intentional change for opaque/semi-transparent RGB; alternatively, if alpha-only morphology is retained for compatibility, state that explicitly as an exception to D1 and test both alpha and RGB. Do not leave this to implementation.

### B-4 — WP5 async test seam and `closeEvent` cleanup conflict with the existing parented-window lifecycle
**Severity:** blocker  
**Affected:** plan D5, WP5, WP8; tasks `WP5-5`, `WP5-6`, `WP8-1`; `tests/test_compositor_window.py`, `ui/compositor/window.py`.

**Evidence**
- `WP5-5` replaces synchronous `_evaluate` with a worker and says `closeEvent` stops timers, cancels/waits for jobs, and leaves no QThreads/timers; it also says to update `_evaluate_now`.
- Existing tests use `_evaluate_now` that stops `_timer` and calls synchronous `_evaluate` (`tests/test_compositor_window.py:57-59`), and the shared fixture teardown is only `window.close()` (`tests/test_compositor_window.py:47-54`). There are 60 tests in that module and no async wait seam.
- Current `CompositorWindow.closeEvent` calls `save_state()`, and for a parented child window **ignores the event and hides instead of closing** (`window.py:521-528`). The render windows hand off to the compositor (`ui/render_window.py`, `ui/animation_render_window.py`, `ui/fragments/render_window.py`), so a hidden child can retain its debounce timer or in-flight worker if cleanup is placed after the parent branch or only in `closeEvent` final path.
- `WP8-1` says the leak guard should be introduced with WP5, but it is listed as a WP8 task; `WP5-5`’s own acceptance requires no threads/timers yet lacks the guard fixture.

**Required fix**
- Define a single deterministic seam in `WP5-5` (for example `evaluate_sync()`/`wait_for_evaluation()` on the window) and list all `_evaluate_now` call sites to update; add tests for stale result ordering using controlled signals, not sleeps.
- Move cleanup (timer stop, cancel generation, wait for worker, cache release) **before** the parented hide branch in `closeEvent`, and also handle `hideEvent`/re-show if hidden windows can remain alive. Ensure `save_state()` still runs on hide.
- Introduce the no-thread/no-timer teardown guard in `WP5-5` (not only `WP8-1`) and make it cover hidden parented windows as well as top-level close. Use a window-owned `QThreadPool`/`QThread` (or documented ownership) so teardown assertions are not polluted by unrelated app tasks.
- Update `WP5-5` acceptance to explicitly include the parented-handoff close path from the render windows.

### B-5 — WP6-1 schema field naming and malformed-input behavior contradict current code and each other
**Severity:** blocker  
**Affected:** plan D6, WP6 exit; tasks `WP6-1`, `WP5-4`; `graph.py`.

**Evidence**
- Current `GraphNode` field is `title_override` (`graph.py:33-38`), but `CompositorGraph.to_dict()` serialises the node key as `"title"` (`graph.py:484-485`) and `from_dict()` reads `raw.get("title", "")` (`graph.py:503`). `WP6-1` says nodes include `"title_override"` in the v3 field matrix while also promising v1/v2 compatibility; either key choice changes existing saved graphs unless both are accepted/emitted deliberately.
- Current `from_dict` is deliberately tolerant: it skips malformed nodes and links rather than raising (`graph.py:493-518`). `WP6-1` acceptance says “malformed structure raises clear `ValueError` without partial mutation”, while its risk says “keep `from_dict` tolerant of extra unknown fields for forward compatibility”. `CompositorGraph.copy()` and undo/redo depend on `from_dict(to_dict())` (`graph.py:531-533`, `document.py:77-95`), so a stricter parser can turn previously loadable undo entries/presets into failures.

**Required fix**
- Define v3 keys explicitly: keep `"title"` as the on-disk key with `"title_override"` accepted as an alias (or document a migration), and list exact JSON examples in `WP6-1`. Do not silently rename without a migration reader/test.
- Split validation policy into: (a) type/shape validation of the top-level envelope (raise `ValueError`), (b) per-entry tolerance for unknown/malformed entries (skip with diagnostics) for `from_dict`/undo/presets, and (c) strict validation for new import/effect/embedded-graph readers (`import_graph`, `read_embedded_graph`, effect fragments). Add tests for each policy and ensure `copy()`/undo round-trip never hits the strict path.
- Specify how `CompositorGraph` metadata/title is stored, copied, and optionally edited; no UI task currently exposes graph title, so either add a minimal UI surface or state it is API-only/deferred.

### B-6 — WP5 memoisation premise is false, and lazy Switch conflicts with current validation
**Severity:** blocker  
**Affected:** plan D5; tasks `WP5-1`, `WP5-2`, `WP5-3`, `WP5-4`; `evaluate.py`, `graph.py`.

**Evidence**
- `evaluate.py:5-7` docstring claims “every port is memoised by `(node_id, socket_key)`”, but the implementation stores `_outputs: dict[str, dict[str, Value]]` keyed only by `node_id` (`evaluate.py:56,64-79`) and `_compute` computes all outputs in one call (`evaluate.py:95-108`). `WP5-1` says to check cancellation “between socket outputs”, and `WP5-3` says “memoisation remains per `(node_id, socket)`”.
- `WP5-3` says only the selected `switch` input is pulled and that unselected unwired branches should not be required, but `graph.validate()` currently reports missing required inputs for non-input nodes (`graph.py:418-423`), and the window calls `validate()` independently of evaluation (`window.py:260`). The task itself says “Validation can still allow/require links on all sockets as today (do not reject optional unselected sockets)” — these two acceptance positions conflict. Current switch sockets are `input1..input4` (`nodes.py:554-555`), and `_switch` falls back to the first present input if the selected one is missing (`nodes.py:2203-2209`).

**Required fix**
- Correct the evaluator model in `WP5-1`: either retain per-node memoisation (valid and simpler; output dicts already contain every output together) and remove “between socket outputs”/per-port claims, or explicitly refactor to per-socket computation with tests. The cancel check should be specified as before each node computation (and before pulling each required input link if desired), consistent with actual granularity.
- Decide and document Switch validation semantics: either unselected sockets remain required by static `validate()` (then lazy evaluation only avoids computation, not validation errors), or `validate()` gains parameter-aware required inputs for `switch`/`switch_data` and tests cover unconnected unselected sockets. Align the acceptance criteria in `WP5-3`, `WP5-1`, and `WP4-3` accordingly.
- Confirm `switch_data` socket names/selectors from `_DEFINITIONS` before promising lazy support.

---

## High-severity findings (required)

### H-1 — Diagnostics/error types are defined in four tasks with no stable owner or isolation policy
**Severity:** high (required)  
**Affected:** tasks `WP3-7`, `WP4-2`, `WP4-3`, `WP5-1`, `WP5-4`, `WP4-7`; `evaluate.py`, `nodes.py`, `window.py`.

**Evidence**
- `WP3-7` defines `EvaluationError`; `WP4-3` introduces a structured diagnostic record and says `GraphEvaluator` accepts a diagnostics list/sink; `WP4-2` requires `_read_image` to record structured diagnostics; `WP5-1` says diagnostics types “may be extended”; `WP5-4` emits warnings for muted non-spliceable kinds; `WP4-7` displays everything.
- Current `window._evaluate` catches a single broad `Exception` around all `evaluate_all` and discards all images on error (`window.py:267-272`). Current `_read_image` catches every exception and silently returns zeros (`nodes.py:2609-2613`), and current `graph.validate()` is separately displayed.

**Required fix**
- Define one diagnostic/error model in the earliest task that needs it (`WP3-7` or a new small prerequisite task before WP3-7) with a single Qt-free dataclass, severity, node id/kind/title, message, detail/exception, and whether evaluation raised or recovered. Have `WP4-2`, `WP4-3`, `WP5-1`, and `WP5-4` extend that same type, not redefine it.
- State per-node failure isolation semantics explicitly: whether `evaluate_all` catches per-node exceptions into diagnostics and continues with defaults, or aborts the job; whether `evaluate`/`evaluate_all` retain raising for legacy callers; and how multiple viewers behave when one branch fails. Add tests for both legacy and job APIs.
- Decide whether `validate()` problems and evaluation diagnostics share a UI list or remain separate (WP4-3 says distinct or clearly grouped; pick one).

### H-2 — Display-transform setting is honoured by LDR save before it is honoured by the viewer
**Severity:** high (required)  
**Affected:** plan D3, D7; tasks `WP1-5`, `WP7-1`, `WP7-4`; `window.py`.

**Evidence**
- `WP1-5` explicitly says “preview still uses default sRGB until the selector task `7.1`; ensure setting is honoured by LDR export now”, while D3 says display transform is “used by both viewer and display export”. A persisted non-sRGB value (or future registry entry) can therefore affect saves while the canvas still looks sRGB, violating user expectation and making offscreen tests of save vs preview inconsistent.
- `WP7-1` then changes all canvas previews and LDR saves, and `WP7-4` adds inspect viewer. `window._evaluate` currently converts with `to_display_rgba8` hard-coded (`window.py:275-278`).

**Required fix**
- Either wire `self._display_transform` into `_evaluate` preview conversion in `WP1-5` (using the registry helper from `WP1-2`) and test persisted custom transform affects both preview and save, or explicitly state in the plan that non-sRGB settings are save-only until WP7-1 and add a test asserting that documented temporary asymmetry; the former is cleaner. Keep raw `_composites` unchanged and convert only at paint/save time.
- Ensure `open_with_path`/`_read_source`/active-viewer change/theme recolour all re-render from raw arrays with the current transform without re-evaluation (`WP7-1` requirement).

### H-3 — WP6-2 embedded graph metadata needs a concrete per-format convention and reader behavior
**Severity:** high (required)  
**Affected:** plan D6; tasks `WP6-2`, `WP6-7`; `render/output.py`, `render/png_tiff.py`, `compositor/io.py`.

**Evidence**
- PNG text is written as Latin-1 `tEXt` with replacement (`render/png_tiff.py:26-39`), so arbitrary title/path JSON can corrupt unless ASCII-escaped (`ensure_ascii=True`) or written as iTXt. TIFF uses one `ImageDescription` field (`output.py:203-206`), JPEG/WebP/AVIF/HEIF/JXL share one comment/UserComment field (`output.py:196-217`), SVG writes one leading XML comment and `read_embedded_parameters` extracts only the first `<!--\n...\n-->` (`output.py:242-250,266-269`). EXR stores string attributes cleanly (`render/exr.py:108-123,126-156`).
- `WP6-2` leaves the support matrix as “e.g.” and says combined convention only if reliable; acceptance says “PNG and EXR (and any other supported format per matrix)”. It does not define exact key names, delimiter/length limits (PNG keyword ≤79 bytes), or how the second payload coexists with the recipe in EXR (`options.parameters` plus `fractalchemy:recipe`) and existing `read_embedded_parameters`.

**Required fix**
- Pin the exact matrix and encoding in `WP6-2`: supported formats (at minimum PNG, EXR, SVG if reader extended, and TIFF/JPEG only if a tested combined format is defined; otherwise explicitly unsupported), exact constants (`GRAPH_METADATA_KEY`, `SaveOptions.graph_json` and how `replace(options, ...)` preserves it), ASCII JSON or iTXt for PNG, EXR attribute name, SVG comment delimiter/second-comment reader change, and behavior of `read_embedded_parameters` versus the new graph reader. Add tests with non-Latin-1 titles/paths and ensure all renderer metadata tests (`tests/test_final_render.py`, `tests/test_compositor_window.py:589`) still pass unchanged.
- Confirm `SaveOptions` additions are optional with defaults and that all renderer call sites (`animation/render_job.py:208`, `render/final_service.py:148`, `fragments/gl/final.py:282`, `ui/three_d/render_window.py:207`, `ui/fragments/file_actions.py:255`) are unaffected. Also note `save_linear_image` (WP1-3) must accept/forward the new field.

### H-4 — WP6-6 under-delivers D6 until WP7-8, and WP7 dependency ordering is awkward
**Severity:** high (required)  
**Affected:** plan D6, D7, sequencing; tasks `WP6-6`, `WP7-5`–`WP7-8`, `WP6-8`, `WP7-9`.

**Evidence**
- D6 says “Saving a selection as an effect is additive” and WP6 exit implies reusable effects complete, but `WP6-6` explicitly implements only single-selected-node extraction and defers multi-selection to `WP7-8`. `WP7` is ordered after WP6, yet WP7 depends on WP6 effect core for selection actions (`Ordering` section). A WP6 review would ship a knowingly incomplete user-facing action.
- `WP7-8` says “Replace WP6’s single-selection save-as-effect path”, meaning temporary UI/action code is written and replaced rather than extended; this adds churn and risks two implementations if ordering slips.

**Required fix**
- Either move multi-node selection (`WP7-5` core selection API) earlier (even before WP6-6 UI), so WP6-6 can use `selected_ids()` and implement full extraction once, or explicitly mark WP6-6 as partial and move its save-as-effect UI action entirely to WP7-8, keeping WP6 core/effect file APIs only. Update WP6 exit criteria and `WP6-8` docs so they do not claim multi-node effect saving until WP7-8.
- Ensure effect extraction boundary rules (exactly one incoming/outgoing boundary link) and fresh-id/counter semantics are tested in core before UI wiring.

### H-5 — WP5-7 Draft proxy is a large, under-specified scope expansion
**Severity:** high (required)  
**Affected:** plan D5, WP5; tasks `WP5-7`, `WP5-8`; `nodes.py` (all processors), `window.py`, `save_dialog.py`.

**Evidence**
- `WP5-7` requires auditing/adjusting pixel-unit parameters across blur/box/median/bilateral/denoise/defocus/motion/zoom/radial radii/sizes, morphology, pixelate, transform/shift translations, border widths, grid/checker/noise sizes, stroke/shadow/lens offsets, etc., plus explicit Resize/Reformat dimensions, while preserving normalized params. The current core passes raw `params` into processors and has no parameter-unit metadata; there is no centralized list of which param is pixel-unit vs normalized (`nodes.py` definitions/processors are spread across the file).
- Save-while-draft has no chosen behavior: the task says either synchronously evaluate full-resolution or block/disable Save until whole-res result completes, and `save_composite` may accept a proxy flag. That choice affects async job internals, dialog error handling, modal flows, and tests.

**Required fix**
- Before `WP5-7`, add an explicit parameter-unit metadata/audit table to node specs (or set WP5-7 as a separate follow-on after WP5 async/cache is stable, matching the plan’s own “draft follows only after this is stable”). Define the scaling contract in `EvalContext` and list every affected node in the task, with a coverage test.
- Choose one Save contract now: either (a) Save disables/blocks with clear status while proxy/stale, with a full-res request button, or (b) Save awaits a full-res evaluation through the same job API and only then writes. Specify cancellation/error/timeout behavior, no modal deadlock, and test that a proxy result can never reach `save_composite`/`_write`. Add explicit acceptance for full-res dimensions/HDR/alpha under draft active.

### H-6 — EXR metadata/alpha contract, save_composite signature compatibility, and 5-arg test monkeypatch need explicit handling
**Severity:** high (required)  
**Affected:** tasks `WP1-3`, `WP1-4`, `WP6-2`; `compositor/images.py`, `render/output.py`, `ui/compositor/save_dialog.py`, `window.py`, tests.

**Evidence**
- `images._load_exr` treats `fractalchemy:alpha` strings by substring (`"associated"`/`"premultiplied"`/`"none"`, `images.py:108-119`) and always unpremultiplies associated EXR RGB; `fractalchemy:colorspace` is surfaced as metadata (`images.py:122-125`). `WP1-3` says linear colourspace attribute text must differ from the existing display-referred wording, and `WP1-4` requires correct reload/unpremultiply. The exact new strings and compatibility with foreign/own EXRs must be specified and tested; do not accidentally change whether the loader detects associated alpha.
- `WP1-4` adds `display_transform="srgb"` to `save_composite`, but existing window tests monkeypatch `save_composite` with a 5-argument lambda (`tests/test_compositor_window.py:602-603`), and `_write` currently calls it with five args (`window.py:501`). If `_write` starts passing six arguments, that test fails even though 5-positional calls still work for the real function. Tests also monkeypatch `CompositorSaveDialog` and expect recipe readback (`test_compositor_window.py:574-591`); EXR HDR assertions are not present there yet.

**Required fix**
- Specify the exact EXR attribute contract and add round-trip tests through `compositor.images._load_exr` (transparent/opaque, >1 values, half/float, foreign EXR) in WP1-3/WP1-4, including expected loader notes/alpha mode/colorspace text.
- Update the 5-arg monkeypatch test deliberately in WP1-4 (or keep `_write` calling `save_composite` with keyword only when non-default; either way document required test update). Add a window-level EXR HDR test asserting linear values survive and recipe/graph metadata remain readable.
- Add a regression check that all existing renderer callers’ `SaveOptions` construction and `save_image` behavior are byte-for-byte unchanged.

### H-7 — Multi-selection/document gesture semantics and clipboard focus/shortcut rules need pinning
**Severity:** high (required)  
**Affected:** tasks `WP7-5`, `WP7-6`, `WP7-7`, `WP7-8`; `document.py`, `canvas.py`, `window.py`.

**Evidence**
- `CompositorDocument._apply` only records when `to_dict()` changes (`document.py:98-106`); `begin_gesture` merges edits by suppressing later records (`document.py:57-75`). `GraphCanvas` exposes only single `selected`/`select(node_id)`/`selection_changed` (`canvas.py:178-198`), and `window._on_selection_changed` treats the node id as a single selected node (`window.py:295-303`). `remove_node` catches protected-node `ValueError` and returns `False` (`document.py:142-148`), and `can_remove` protects Input and the last Output (`document.py:150-157`).
- `WP7-5` says multi-drag uses one gesture/undo step and multi-delete deletes “all selected removable nodes as one undo step” while skipping protected nodes; it does not define the all-protected/no-op case or how `selection_changed`/properties panel behave when the primary selected node is removed. `WP7-7` uses system clipboard text and `QApplication.clipboard()` but does not specify MIME/format marker, focus rules vs existing `Ctrl+C`/`Ctrl+V` global actions, or test isolation of the system clipboard. `WP7-6` mute has the same batch-gesture concern.

**Required fix**
- Add explicit document batch APIs (e.g. `move_nodes`/`remove_nodes`/`set_muted_many`) or specify `begin_gesture` use with tests for no-change/protected-only selections; define primary-selection pruning after undo/redo/delete/replace and signals emitted. Preserve `canvas.selected` and single-node tests as required.
- Specify clipboard MIME type and fallback text marker/version, when canvas intercepts copy/paste (focus/shortcut context), conflict checks with existing shortcuts (`Shift+A`, `Ctrl+Z/Y`, `Ctrl+S`, `Delete`), and clipboard restore in tests. Use fresh ids via graph counter/`_max_suffix`, excluding Input/Viewer as stated.
- For editor gestures, add tests that one user gesture produces exactly one undo step even if multiple document calls occur and that redo restores all nodes/links/positions/mute state.

### H-8 — Alpha helper policy (`unpremultiply`, threshold, clamping, hidden RGB) is underspecified
**Severity:** high (required)  
**Affected:** plan D1, WP2; task `WP2-1`; `nodes.py`.

**Evidence**
- `WP2-1` says `unpremultiply` uses “where alpha ≤ epsilon, RGB = 0; never divide by zero; optionally clamp alpha to 0..1” and `run_premultiplied(..., include_alpha=True)` passes premultiplied RGBA; D1 says straight-alpha linear float32 and hidden RGB must not bleed. Current `_blur_image` already premultiplies/unpremultiplies safely (nodes.py:943-956), while `_shift`/`_sample` operate per-channel without premultiplication (`nodes.py:1027-1041`). Alpha may be negative/NaN? HDR images via `images._load_exr` currently use `_unpremultiply` threshold `1e-8` (`images.py:140-142`) and preserve RGB 0 under zero alpha.

**Required fix**
- Pin exact formulas and constants: epsilon value, behavior for alpha in `(0, epsilon)`, negative/NaN alpha, whether alpha is clamped in helpers or only at display/format edges, and whether hidden RGB is explicitly zeroed on `unpremultiply` round-trip. State whether `include_alpha=False` operations leave alpha bit-identical and whether `run_premultiplied` accepts arbitrary callbacks that change shape (domain interactions). Add unit tests for these edge cases before processor migration.

---

## Medium-severity findings (required unless marked optional)

### M-1 — WP3-3 risk statement about `_fit_shape` is factually wrong
**Severity:** medium (required)  
**Affected:** task `WP3-3` risk; `nodes.py`.

**Evidence:** `_fit_shape` uses `ndimage.zoom(..., order=1, mode="nearest")` (`nodes.py:780-795`), i.e. bilinear-ish order-1 interpolation plus crop/pad, not nearest. The risk claims “uses `ndimage.zoom` with nearest”. This affects expected appearance-change notes and resampling tests.

**Required fix:** Correct the risk/notes to say bilinear (`order=1`) zoom plus crop/pad, and update `WP3-3` test/regression expectations accordingly. Destructive crop/pad behavior (especially top-left crop/pad with zeros) should be explicitly mentioned in the dimension migration notes.

### M-2 — Domain-policy classification edge cases and `to_image` API need concrete decisions
**Severity:** medium (required)  
**Affected:** tasks `WP3-1`, `WP3-2`, `WP3-4`, `WP3-5`; `nodes.py`.

**Evidence:** `to_image`/`to_mask`/`to_scalar`/`to_vector` currently coerce through `_fit_shape`/`_fit_channels` to context (`nodes.py:812-872`), and `process_node` converts outputs back to context (verify in `nodes.py` around process_node). `WP3-1` classifies `read_image` as generator and says resample to context; `WP3-2` says `to_image(existing_image, context)` no longer changes dims when image differs; `WP3-5` combine inputs resample auxiliary only. If `to_image` no longer fits by default, every processor that relies on implicit coercion must be migrated or given explicit domain target, but the task only says “mechanical updates in 3.3–3.5”. Mask/image conversions (e.g. `to_mask` of an image taking alpha) and scalar broadcast should state whether they use resolved domain or context and what happens on missing/mismatched inputs.

**Required fix:** Add an explicit migration checklist/count by processor family, define `to_*` target-resolution precedence and fallback/diagnostic semantics, and state whether `process_node` wraps/returns outputs without coercion or converts via a domain-aware helper. Include representative tests for `to_mask` on image inputs, scalar utility inputs, and missing-primary fallback.

### M-3 — Time migration facts and feasibility note 10 are stale/incorrect
**Severity:** medium (required for task accuracy; note is low)  
**Affected:** task `WP4-4` risk, feasibility note 10; `nodes.py`, tests.

**Evidence:** Current Time node default is `_i("frame", …, 1)` and `_time` uses `params.get("frame", context.frame or 1)` (`nodes.py:2630-2633`); `WP4-4` correctly notices default 1 but asks to re-read. No existing compositor tests mention Time/frame (`grep` over `tests/test_compositor*` finds no Time test), so feasibility note 10’s claim that “existing tests … assert … Time default behaviour” is false. Existing pinned tests that **do** need intentional updates are `test_compositor.py:171` (sRGB display conversion must match or change deliberately), `test_compositor.py:226` (source-switch history; WP4-6 does list it), `test_compositor_typed.py:227` (Read Image fallback), `test_compositor_typed.py:282` (schema version 2), and `test_compositor_window.py:602-603` (5-arg save monkeypatch).

**Required fix:** Confirm current default 1 → 0 in WP4-4 and replace “confirm whether default was 1 or 0” with the verified value; correct feasibility note 10 and add a consolidated “tests intentionally updated” list with each filename/line and owning task. Add explicit `Time` unit tests since none currently exist.

### M-4 — Async invalidation scope omits several graph-replacing and UI reset paths
**Severity:** medium (required)  
**Affected:** tasks `WP5-5`, `WP5-6`, `WP4-5`, `WP6-3`, `WP6-7`; `window.py`, `document.py`.

**Evidence:** `window._load_preset` manually stops timer and clears selection/collapsed/viewer images/active viewer/composites before `replace_graph` (`window.py:423-438`). Undo/redo and `CompositorDocument.replace_graph` notify via `_notify`; `reset_to_default`, preset load, graph import, embedded-graph recovery, and frame/display-transform changes all affect evaluation or UI state. `WP5-5` lists `_evaluate`, `_on_changed`, `_read_source`, `open_with_path`, `refresh`, `_on_selection_changed`, `closeEvent`, `__init__`, action refresh, but not `_load_preset` or graph import/recovery. `window._read_source` clears `_composites` and calls `_evaluate`; with async it must cancel/advance generation before/while reloading and handle stale source results.

**Required fix:** Add an explicit “every evaluation-triggering entry point” checklist in WP5-5/WP5-6 including preset load/reset, undo/redo, graph import/recovery, frame change, source reload/switch, active viewer change, display transform change, and window hide/close. Specify generation/cancel behavior and UI reset for each; add tests for stale result after undo/redo and preset/import replacement, not only rapid edits.

### M-5 — WP6-5 packaging and WP8 benchmarks wording conflict with the repository
**Severity:** medium (required wording decision; optional implementation)  
**Affected:** tasks `WP6-5`, `WP6-8`, `WP8-1`, `WP8-5` (plan WP8 describes benchmarks); repo root.

**Evidence:** No top-level `pyproject.toml`, `setup.py`, `setup.cfg`, or `MANIFEST.in` exists; no `benchmarks/` directory exists (only `tools/` and `plans/`). Feasibility notes 8/9 already flag this. Plan WP8 says “Update tests, benchmarks, README…”, which suggests a benchmark artifact that does not exist.

**Required fix:** Decide package-data strategy now: prefer JSON beside Python loaded via `Path(__file__).parent` or `importlib.resources`, or embed built-ins in a Python module to avoid manifest work; add a test that loads from source and documents the absence of packaging metadata. Change plan WP8 wording from “benchmarks” to deterministic call-count/cache-reuse tests or add a small explicit benchmark script task with clear scope. *(If the project intentionally has no packaging manifest, this is an optional docs cleanup; do not invent one solely for this plan.)*

### M-6 — Inspect viewer A/B semantics and repaint/performance strategy need a decision
**Severity:** medium (required decision; performance caching optional)  
**Affected:** plan D7; tasks `WP7-2`, `WP7-3`, `WP7-4`; new `inspect.py`.

**Evidence:** D7 says “input/output A/B compare” without defining “input”; `WP7-2` assumes A = source Input image and B = active Output composite, while another plausible reading is the active Output’s immediate upstream socket vs its output. `WP7-3` maps hover/readout through fit/100%/pan and requires tests without fragile painting. No performance target exists for converting full HDR float images to display/QImage on every repaint at 100% zoom.

**Required fix:** Confirm A/B definitions and handle differing dimensions/alpha; specify nearest-pixel mapping and coordinate conventions under HiDPI; expose testable readout accessors. Avoid re-running evaluator or starting jobs for any viewer interaction. Cache converted display QImage per `(raw result identity, transform id)` or document that conversion occurs only on image/transform change, not on every paint (optional suggestion: add a small performance test with a large synthetic image).

### M-7 — WP2-6 Porter-Duff mode scope description conflicts with declared node spec
**Severity:** medium (required)  
**Affected:** tasks `WP2-6`, `WP2-5`; `nodes.py`.

**Evidence:** Declared `porter_duff` modes are `("Over", "In", "Out", "Atop", "Xor", "Under")` (`nodes.py:551-553`), and `_porter_duff` currently implements those six with `Over`/`Under` delegating to `_over` (`nodes.py:2182-2200`). `WP2-6` gives an example list including `Source Over`, `Destination Over`, `Clear`, `Plus/Lighter`, etc., then says “verify exact mode names/defaults … don't invent modes not in the node spec”. That example creates scope ambiguity and misstates the existing modes.

**Required fix:** State explicitly that only the six declared modes are in scope for compatibility, or add an explicit plan decision to introduce new modes with UI/spec/serialization changes. Remove `_over` from `WP2-6` ownership; have both tasks share the `WP2-5` compositing helper.

### M-8 — `_color_space`/transfer-function interactions with WP4 linear colour params need explicit audit
**Severity:** medium (required)  
**Affected:** tasks `WP1-1`, `WP4-1`; `nodes.py`.

**Evidence:** `_color_space` directly calls `_srgb_to_linear`/`_linear_to_srgb` on image RGB (`nodes.py:1379-1385`) and is a user-facing colour-space conversion, while D4/WP4-1 linearises **colour parameters** at consumption. `WP4-1` says “all current `_colour(` sites must be audited” but does not mention `_color_space`, and `WP1-1` says to delete duplicates in `nodes.py` without naming its transfer helpers. There is a risk of either double-decoding colour params passed through Color Space nodes or accidentally treating the node’s explicit conversion as redundant.

**Required fix:** Document `_color_space` as an explicit image transfer operation that uses the shared functions with the same formulas, and decide whether its defaults/labels remain unchanged; add a test that colour parameter linearisation and Color Space node conversion are distinct and not applied twice. Ensure `parse_colour`/UI remain display-coded.

---

## Low-severity / factual updates

### L-1 — Stale test counts in task header
**Severity:** low (required factual correction)  
**Affected:** tasks header (`Test counts` / code anchors).

Current actual counts: `tests/test_compositor.py` has 28 `def test_` functions, `tests/test_compositor_typed.py` has 27, and `tests/test_compositor_window.py` has 60 (1069 lines). The task breakdown says 31 and 30. Update the header so planning/coverage claims are accurate.

### L-2 — Offscreen configuration already exists; avoid duplicate/ambiguous WP8-1 work
**Severity:** low (optional/required clarity)  
**Affected:** `WP8-1`, `tests/conftest.py`.

`tests/conftest.py:6` already sets `QT_QPA_PLATFORM=offscreen` at import, and `tests/conftest.py:80-89` already provides a polling `wait_until` helper. `WP8-1` should say “verify/retain” offscreen setup and add the missing deterministic async seam/no-thread/no-timer guard; do not claim this as new setup. Note `pytest.ini` currently has only `quit_prompt` and `slow` markers, so any new marker/guard should be documented.

### L-3 — `WP4-5` `_evaluate_now`/timer risk is already flagged elsewhere but should be coordinated with `WP5-5`
**Severity:** low (optional folding)  
**Affected:** `WP4-5` risk, `WP5-5`, tests.

`WP4-5` mentions `_evaluate_now` care; since WP5-5 owns the async seam, move that seam change to WP5-5/WP8-1 and state WP4-5 tests should use the eventual seam or the current `_evaluate` only until WP5-5. This avoids two competing helper designs.

### L-4 — Plan WP8 “benchmarks” vs feasibility note 8
**Severity:** low (optional)  
**Affected:** plan WP8, feasibility note 8, `WP8-1`/`WP8-5`.

Plan WP8 says “Update tests, benchmarks, README…”, while no `benchmarks/` exists and task test strategy explicitly prefers call-count tests over wall-clock thresholds. Either change the plan’s word to “deterministic performance/call-count tests” or add an explicit benchmark script/task (with a clear artifact path). The former is consistent with the rest of the plan.

### L-5 — Test/update list should be consolidated and owned
**Severity:** low (required for predictability, small effort)  
**Affected:** `WP4-6`, `WP4-2`, `WP6-1`, `WP1-4`, `WP8-3`.

Pinned tests that must change or be deliberately constrained: `tests/test_compositor.py:171` (display sRGB preservation), `tests/test_compositor.py:226` (history retention → cleared per WP4-6), `tests/test_compositor_typed.py:227` (Read Image fallback → diagnostic + transparent), `tests/test_compositor_typed.py:282` (version 2 → 3), `tests/test_compositor_window.py:602-603` (5-arg save monkeypatch). `WP4-6` already names its two tests; the others are only implied by general notes. Put the full list in one place (probably `WP8-3` cross-referenced from each task) so implementers update them in the owning commits, not accidentally break suites.

---

## What the plan gets right / feasibility notes check

- **Feasibility note 1 (WP3 blast radius): confirmed.** `to_image`/`to_mask`/`to_scalar`/`to_vector` funnel through `_fit_shape`/`_fit_channels` against `EvalContext` (`nodes.py:780-872`), and `viewer_image` coerces again at `evaluate.py:92`. The plan correctly treats WP3 as invasive and adds a coverage matrix/test.
- **Feasibility note 2 (cancellation granularity): confirmed.** SciPy filters cannot be interrupted mid-call; cooperative node/port-boundary cancellation plus generation discard is the realistic contract. (Note B-6: the evaluator currently memoises per node, so “between socket outputs” must be corrected to “between nodes”.)
- **Feasibility note 3 (existing sync window tests): confirmed.** `_evaluate_now` (`tests/test_compositor_window.py:57-59`) and 60 window tests depend on synchronous `_evaluate`; deterministic seam updates are necessary.
- **Feasibility note 4 (metadata formats): confirmed and expanded in H-3.** PNG Latin-1 `tEXt`, single TIFF/JPEG fields, SVG first comment, and EXR attributes are accurately identified.
- **Feasibility note 5 (packaging): confirmed.** No top-level packaging manifest or `benchmarks/`; module-relative effects or embedded data is the low-risk path.
- **Feasibility note 6 (A/B ambiguity): confirmed and remains unresolved in tasks (M-6).**
- **Feasibility note 7 (effects ordering): confirmed and expanded in H-4.**
- **Feasibility note 9 (plan outside repo): confirmed.** Plan is under `/home/stan/.opencode/plan`, so marking it historical is local; `WP8-4` correctly mirrors status in `TASK_STATE.md`.
- **Feasibility note 10: partly inaccurate.** Schema version 2, Read Image fallback, and display-uint16 save tests are real pinned tests (with exact locations above), but no existing compositor test asserts Time default behavior. Correct this and the test count header.

## Suggested additional acceptance criteria (required where noted)

1. **Required (WP1):** explicit test that `CompositorSaveDialog` + `save_composite` EXR writes full-range float32 by default (or the chosen default), linear values survive `images._load_exr`, opaque EXR has no A channel, transparent EXR round-trips both half/float, and recipe/graph attributes coexist without breaking `read_embedded_parameters(..., "compositor")` and `"flame"`.
2. **Required (WP2):** an explicit alpha-helper contract test matrix (NaN/negative alpha, epsilon threshold, hidden RGB zeroing, HDR >1, opaque bit-identity) plus one single-owner list of migrated functions so parallel WP2 commits do not conflict.
3. **Required (WP3):** a data-driven test over every `NODE_KINDS` entry confirming both domain policy classification and `output.shape` for explicit/inherit/generator/combine, and a negative test that mismatched domains produce the documented diagnostic/error rather than implicit stretching.
4. **Required (WP5):** deterministic tests using a controlled fake worker/signal (no `sleep`) for newest-token-wins, stale-source/undo/redo/preset invalidation, cache reuse minding `frame`/`muted`/proxy/domain, no QThreads or timers after **both** top-level close and parented hide, and Save never accepting a proxy result.
5. **Required (WP6):** schema v3 round-trip test including `muted`, graph metadata/title, counter, unknown extra fields, malformed top-level vs per-entry policy, plus an exact per-format embedded-graph metadata matrix test with non-Latin-1 text.
6. **Required (WP7):** single-gesture multi-drag/multi-delete/mute tests with undo/redo, copy/paste clipboard tests restored afterward, inspect viewer tests monkeypatching the evaluator to raise on any call and asserting zero timer starts, and display transform tests proving preview and LDR save use the same registry entry.

## Bottom line

Fix the blockers before parallel work begins: resolve WP1-1/WP4-1 ownership, make the EXR depth/metadata contract implementable with `SaveOptions`, assign unique function ownership in WP2 and decide morphology semantics, move the async test seam/teardown guard into WP5 and handle parented hide, define v3 schema keys/strictness, and correct the evaluator memoisation and Switch validation premises. Also tighten diagnostics ownership, embedded metadata matrix, effect multi-selection ordering, draft scope, and test/update ledger. The plan’s core direction remains sound and should proceed once these contracts are pinned.
