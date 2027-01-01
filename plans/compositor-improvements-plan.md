# Fractalchemy Compositor — Correctness, Performance, and Workflow Plan

Status: historical / implemented — revised v2 after codebase critique, with the final 59-task breakdown and concrete test specification; all WP1–WP8 tasks are completed and verified on branch `compositor` (see `TASK_STATE.md`).
Implementation status: WP1 (linear save/display boundary), WP2 (alpha contract), WP3 (raster domains), WP4 (colour parameters, Read Image resolution and diagnostics, Time offset, frame control, source-switch history reset, facts/properties UI, migration documentation), WP5 (snapshot evaluation job, bounded session cache with upstream fingerprints, lazy parameter-aware Switch evaluation and validation, GraphNode.muted bypass semantics and persistence, window-owned Qt worker with generation tokens, window session cache lifecycle and invalidation, asynchronous/cache/Switch/mute documentation), WP6-1 (graph schema v3 with optional title metadata and split strict/tolerant readers), WP6-2 (embedded machine-readable graph JSON in PNG, EXR and SVG plus strict readback), WP6-3 (deterministic `.fcomp.json` graph export/import with strict validation and Graph menu actions), WP6-4 (strict effect fragment schema plus extract/apply core with one-step document undo), WP6-5 (packaged built-in effects plus strict atomic effect-file load/save) WP6-6 (wire selection, Effects menu/context actions, apply/import effect UI with validation and status feedback) and WP6-7 (explicit recover-graph-from-image UI over the strict embedded-graph reader) and WP6-8 (pinned docs-sync tests for schema v3, the metadata matrix, graph files, effects and the WP6 TASK_STATE log) are complete, with WP1-1–WP1-6, WP2-1–WP2-8, WP3-1–WP3-8, WP4-1–WP4-8, WP5-1–WP5-7, WP6-1–WP6-8, WP7-1–WP7-9 (the display-transform selector, the inspect viewer widget, its pixel readout, the window integration that routes raw source/composite arrays into it without a second evaluation, canvas multi-selection with one-step batch drag/delete, the mute/bypass UI with shortcut/context action/dimmed painter state, copy/paste of selected nodes with internal links, Save Selection as Effect over the multi-selection, and the WP7 documentation pass with the shortcut table), WP8-1 (consolidated verification fixtures, deterministic wait seams and the strengthened no-thread/no-timer leak guard), WP8-2 (the final README/docs consistency pass with the link/anchor checker and the symbols/keys cross-check) and WP8-3 (the consolidated migration/intentional-appearance notes with exact values and the audited pinned-test update ledger) and WP8-4 (the final programme status, repo-versioned historical plan note, and conditional external-plan marker with `TASK_STATE.md` links/evidence), and WP8-5 (the final exit-criteria/code-quality/regression audit, pinned package exports, static/evidence/writer-regression tests and the end-to-end offscreen smoke workflow) shipped on branch `compositor`; all 59/59 tasks are complete. Track per-task commits in `plans/compositor-tasks.md` and evidence in `TASK_STATE.md`.

This plan turns the compositor review into an implementable programme. It keeps the existing house rules: the
`fractalchemy/compositor/` core stays Qt-free, `fractalchemy/ui/compositor/` remains a thin Qt layer, the shared image
writer and theme system are reused, and every change is covered by offscreen tests.

## 1. Goals

1. Make the advertised image pipeline correct: preserve scene-linear/HDR data on save, honour the straight-alpha
   contract, handle colour parameters in linear light, and let dimension-changing nodes actually change the output
   dimensions.
2. Remove misleading behaviour: source paths and missing files are reported honestly, frame-dependent nodes respond
   to a real frame value, and validation problems are visible.
3. Make interactive editing responsive: long evaluations do not freeze the window, stale results are discarded, work
   is cached incrementally, and unneeded branches are not evaluated.
4. Make graphs reusable and portable: export/import, machine-readable embedded graphs, built-in effects, and reusable
   effect fragments.
5. Make the viewer useful for judging a composite: inspect pixels, channels, display transform, and compare input
   with output.
6. Keep existing saved graphs, presets, render-window hand-offs, and the shared writer compatible unless a documented
   migration or intentional visual correction is required.

## 2. Non-goals for this plan

- Video editing, movie clips, tracking, stabilisation, 3D-object/camera sockets, and Cryptomatte.
- Full OpenColorIO/ICC support, additional filmic/AgX view transforms, or exact Blender node parity.
- A GPU/GLSL compute backend or Draft/proxy preview scaling. CPU correctness, asynchronous execution and caching come first; proxy preview is deferred until the full-resolution path is stable.
- Nested node groups with exposed controls or a non-destructive scene effects stack. This plan adds reusable effect
  fragments; automatic post-render stacks and batch sequence compositing are follow-on work enabled by the portable
  graph format.
- Changing the renderer's normal render output path. The shared writer gains an additive scene-linear entry point; the
  renderer keeps calling its existing display-referred path unless a later plan opts in.

## 3. Architectural decisions

### D1 — One linear, straight-alpha image contract, with explicit alpha-safe helpers

Images in `Value` remain linear, straight-alpha float32 RGBA. Pointwise grading stays simple. Every spatial or
premultiplied operation must use shared helpers rather than ad-hoc channel maths:

- premultiply/unpremultiply RGB with one pinned safe-alpha rule: alpha above `1e-8` divides, alpha at/below `1e-8`
  (or non-finite) yields RGB 0 without changing alpha;
- blur/median/morphological/resample operations that convert to premultiplied RGBA, include alpha in the operation, and
  return straight RGBA; morphology acts on premultiplied RGBA and then unpremultiplies (an intentional appearance
  correction for semi-transparent pixels);
- W3C-style blend/composite operations that compute in premultiplied space and return straight RGB;
- the six Porter-Duff modes already declared by the node (`Over`, `In`, `Out`, `Atop`, `Xor`, `Under`) implemented
  explicitly from their straight-alpha formulas and tested.

Alpha is only clamped at display/format edges. The shared colour helpers live in one module owned by WP1; colour
parameter decoding and the user-requested Color Space image node are distinct and must not be double-applied.

Filter kernels unify on one implementation style. Gaussian blur's existing special case is folded into the shared
helper without changing its result within tolerance.

### D2 — Arrays own their dimensions; `EvalContext` only supplies a default domain

Remove the rule that every value is coerced to the source image's `(H, W)` at every boundary. Each node declares how it
chooses its output domain:

- **inherit**: filters, pointwise grades, mattes, and mask operations use the primary image/mask input dimensions;
- **generator**: sources and constants use `EvalContext.width/height`, the source/reference resolution;
- **explicit**: Crop, Resize, Reformat, Rotate 90, Tile, Border Extend, and similar nodes compute their own dimensions;
- **combine**: multi-input compositing uses the primary/background input dimensions and resamples auxiliary inputs only
  where its declared policy says so (document the socket that sets the output domain).

The viewer, facts panel, and save path use the evaluated output's actual dimensions. Generators still default to the
source resolution; a generator placed after a resize does not implicitly inherit the resized canvas unless a future
canvas node is introduced.

### D3 — Scene-linear save and display transform are separate

Add an additive shared-writer entry point, `save_linear_image()`, that accepts a linear float image directly.
Composite EXR save uses it, preserves values outside `0..1` and float precision, and writes associated alpha when
transparent. For this linear EXR path `SaveOptions.depth == 16` selects half; every other value (including the
compositor dialog's new EXR default of 32) selects float32. The global `SaveOptions()`/renderer defaults remain
unchanged. Display outputs (PNG/TIFF/JPEG/etc.) continue through the shared display-referred writer, using the
selected display transform. The display-transform setting is wired into both the viewer preview and LDR save in
WP1, so a persisted transform never affects saves without affecting the preview.

Introduce a small display-transform registry used by both viewer and display export. The initial shipped transform is
Standard sRGB, matching today's look. A scene-to-display filmic/AgX-style curve is a later registry entry, not part of
this plan's blocker work. NEVER round a linear image through display uint16 on its way to linear EXR.

### D4 — Colour parameters are display-coded at the edge and linear in the pipeline

Colour parameters keep their human-readable `#rrggbb`/`#rrggbbaa` storage and the UI colour picker keeps showing display
colours. A single helper converts their RGB from sRGB display to linear at consumption; alpha is unchanged. All colour
consumers use it (solid, ramps, tints, key colours, shadows, strokes, gradients, maps). Existing graphs keep working but
correctly become darker, as expected for gamma-correct colours; this is recorded in the release notes.

### D5 — Evaluation is a snapshot job with explicit result state

The core exposes an evaluation job that takes a graph snapshot, source image, frame, optional cache, cancellation
callback, and diagnostics sink. A result records viewer images, warnings/errors, and which node failed. The window runs
jobs on a worker thread with a generation token; only the newest result updates the UI, and edits cancel stale work.
A full-resolution save never writes a proxy result.

Memoisation remains **per node** within a job (the existing `node_id -> outputs` model), not per socket; cancellation is
checked before each node computation and before pulling required inputs, acknowledging that C/SciPy calls are not
interruptible mid-call. A session-level bounded cache reuses node outputs whose upstream fingerprint (kind, parameters,
input fingerprints, source identity, frame, domain and muted state) has not changed. Source reload invalidates the
Input fingerprint and therefore its dependents. A node may declare which inputs are required from its parameters;
for Switch, only the selected socket is required by parameter-aware validation and only that branch is evaluated.
Mute/bypass is additive (`GraphNode.muted`) and only splices a single-image-in/out node; other kinds report a warning
and produce defaults. Draft/proxy preview is deferred; no proxy result can ever be saved because no proxy path exists
in this plan.

### D6 — Portable graphs and effect fragments use a versioned schema

Graph serialisation moves to version 3 with backward-compatible readers for v1/v2. The node on-disk key stays
`"title"` (the dataclass field remains `title_override`; `title_override` is accepted as a read alias), and optional
`muted` and top-level graph `title` default safely. `from_dict` stays tolerant for QSettings/undo/presets; new strict
readers for imports, effect fragments and embedded graphs reject malformed envelopes with `ValueError` and never
partially mutate. The human recipe stays; PNG (`fractalchemy_graph` ASCII-Latin-1 `tEXt`), EXR
(`fractalchemy:graph` attribute) and SVG (a second marked XML comment) embed machine-readable ASCII graph JSON.
TIFF/JPEG/WebP/AVIF/HEIF/JXL/BMP keep recipe-only metadata because they have one shared text field; no new container
format is added.

Graphs can be exported/imported as a single `.fcomp.json` file. Effect fragments are a separate validated structure:
a small acyclic graph with exactly one virtual image input and one virtual image output. Applying a fragment to a link
clones nodes with fresh ids, splices the fragment, and is one undo step. Saving a selection as an effect is wired once,
after multi-selection exists in WP7; WP6 provides the core extraction/apply APIs plus apply/import/built-in UI and
whole-graph presets keep their existing meaning. Built-in effects are JSON beside the module (no packaging manifest
is assumed) made from existing node kinds and are copied into the user graph on use. Imported files are validated
before replacing or inserting anything.

### D7 — Viewer inspection is separate from the node canvas

The node canvas keeps showing compact Output previews. Add a dedicated inspect viewer for the active Output with
fit/100% zoom and pan, channel selection (RGB, R, G, B, A, Luma), checkerboard background, A/B compare and pixel
readout with both linear and display values. A is the loaded source Input image and B is the active evaluated Output,
each fit independently and displayed with the selected transform; interactions read evaluated/source images only and
never trigger evaluation. Display transform selection is shared with display preview/export and persisted in settings.

Editor conveniences in scope are mute/bypass, copy/paste of selected nodes with internal links, and multi-selection for
drag/delete. Transform gizmos, reroutes, frames, and automatic layouts are deferred.

### D8 — Honest sources and frames

Read Image paths are absolute or resolve relative to the current source image's directory. Missing/unreadable files
and decoder failures become node diagnostics shown in the window and facts/properties area, not silent transparent
images. Relative paths remain stored as written.

Time currently defaults its `frame` parameter to 1 and outputs that parameter instead of using the context frame.
It will output the current evaluation frame plus its stored offset; the new-node offset default is 0. The window
gets a current-frame control that re-evaluates the graph, default frame 0. Existing saved Time nodes retain their
`frame` parameter key as the offset for migration compatibility.

Switching source images keeps the current node setup but clears undo/redo history, resolving the contradiction with the
plan's "no undo across images" rule.

## 4. Work packages and exit criteria

### WP1 — Scene-linear save and display-transform boundary

Add the additive linear writer path, route EXR composite saves through it, centralise display conversion, and introduce
the sRGB display-transform registry wired consistently into preview and LDR save. The compositor EXR dialog defaults to
float32 while keeping explicit half-float choice; the renderer writer/dialog behavior is unchanged.

Exit criteria:

- A composite containing RGB values above 1.0 and float precision survives 32-bit EXR save/load without clipping or
  a display round trip.
- Transparent EXR remains associated/premultiplied on disk and unpremultiplies correctly on reload.
- LDR formats still produce display-referred uint16 through the shared writer.
- Renderer output is unchanged; writer regression tests pass.

### WP2 — Alpha-correct filters, geometry, and compositing

Create the shared alpha helpers, migrate every spatial/filter/compositing processor that currently bypasses them, and
correct Porter-Duff and blend equations. Audit all node processors and add an explicit list/coverage test so new image
nodes cannot silently opt out of the contract.

Exit criteria:

- Filtering, resampling, and transforming an image with transparent pixels containing deliberately bright hidden RGB
  produces no dark fringe or colour bleed.
- Porter-Duff modes match straight-alpha reference formulas; blend modes match premultiplied W3C reference formulas.
- Opaque pointwise grading results are numerically unchanged.

### WP3 — Real raster domains for dimension-changing nodes

Replace implicit coercion with declared per-node domain rules; update conversions, generators, viewer, facts, and save.
Audit every processor for output-shape correctness.

Exit criteria:

- Crop, Resize, Reformat, Rotate 90, and Border Extend produce and preserve their intended dimensions through the
  viewer and save.
- Inherit nodes preserve input dimensions; generators use the source/reference domain; multi-input nodes document and
  test which socket controls the domain.
- Validation/evaluation reports shape failures or incompatible inputs instead of silently stretching them.

### WP4 — Linear colour parameters, source errors, frames, and source-switch undo

Centralise sRGB conversion, fix colour consumers, resolve Read Image paths, add evaluation diagnostics, wire real
frames to Time, add the frame control, and clear undo on source switch.

Exit criteria:

- `#808080` used by a colour consumer produces about 0.216 linear RGB; white/black are unchanged.
- Missing relative/absolute Read Image files show an error in the UI while other outputs remain previewable.
- Changing the frame changes Time-dependent output; migration of existing Time nodes is tested.
- Undo cannot restore edits from the previous image after a source switch.

### WP5 — Asynchronous, incremental evaluation

Add core job/cancellation/diagnostics, session caching with fingerprinting, parameter-aware lazy Switch branches,
muted nodes, and the Qt worker/generation workflow. Draft proxy mode is deferred as a follow-on.

Exit criteria:

- A slow graph does not block the window event loop; a newer edit cancels or makes the older result irrelevant and
  only the newest result paints.
- Editing one independent branch reuses cached outputs from the other branch.
- Switch evaluates only the selected static input; muted single-image nodes pass through and record no error.
- Cache memory is bounded and invalidated correctly on source reload, undo/redo, resolution/frame change, and both
top-level close and parented hide.

### WP6 — Portable graphs, reusable effects, and built-in looks

Implement schema v3-compatible optional fields, export/import, embedded graph JSON, effect fragments, built-in effects,
and UI actions for applying/importing; saving a selection as an effect is wired in WP7 after multi-selection exists.
Keep presets and per-source QSettings compatibility.

Exit criteria:

- Round-trip export/import preserves nodes, params, positions, links, titles, muted flags, and counter.
- A saved image can be re-opened with its embedded graph recovered when the format supports metadata.
- A fragment applies to a wire as one undo step with fresh node ids and correctly preserved internal links.
- Built-in effects use only existing kinds, validate, and apply cleanly; malformed imports change nothing.

### WP7 — Inspect viewer and editor conveniences

Add the dedicated inspect viewer and the scoped editor actions. Reuse evaluated images, theme roles, and existing
keyboard conventions.

Exit criteria:

- Zoom/pan, channels, checkerboard, A/B compare, and pixel readout are covered offscreen; no additional graph
  evaluation is triggered by viewer interactions.
- Display-transform choice updates viewer and LDR save preview behaviour consistently and persists.
- Mute, copy/paste, and multi-selection each preserve graph validity and produce one undo step per user gesture.

### WP8 — Verification, documentation, and migration notes

Update tests (including deterministic call-count/cache reuse tests rather than wall-clock benchmarks), README,
`docs/compositor.md`, and `TASK_STATE.md`; mark the original plan as historical. Record intentional appearance changes
(alpha, colours, HDR EXR) and schema/migration behaviour.

Exit criteria:

- Existing compositor/core/UI/render-writer test suites pass offscreen; new tests cover every work package.
- No compositor test leaves compositor-owned QThreads or timers running, including after parented-window hide.
- Documentation matches implemented controls, storage keys, formats, and limitations.

## 5. Sequencing and compatibility

Order: WP1 → WP2 → WP3 → WP4 → WP5 → WP6 → WP7 → WP8, with WP8 documentation updated per work package rather than
only at the end. WP1–WP4 are the correctness gate and must land before graph/reuse features. WP5 and WP6 are independent enough to
swap after WP4 if priority changes. WP7 depends on WP5 raw results and WP6 effect core; multi-selection lands before
the save-selection-as-effect UI.

Schema changes are additive. v1/v2 graphs, existing presets, QSettings keys, render-window buttons, and shared writer
callers remain compatible. Alpha/colour corrections intentionally change rendered appearance for affected graphs and
must be called out, not hidden behind a silent migration that preserves wrong maths. Long-running operations must be
cancellable or generation-safe; threaded code must not touch Qt widgets from the worker.

## 6. Test strategy

- **Numeric unit/reference tests** for colour conversion, alpha helpers, Porter-Duff, blend modes, filters, and resampling
  using small synthetic arrays with analytically known results.
- **Pipeline tests** through `evaluate`/`evaluate_all` for dimensions, diagnostics, frames, cache invalidation, lazy
  branches, and context policies.
- **Round-trip tests** for EXR HDR precision/alpha, schema v1/v2/v3 migration, embedded graph metadata, import/export,
  and effect insertion.
- **Qt offscreen tests** for threading/cancellation, frame control, viewer interactions, undo on source switch, and
  editor operations; wait deterministically for jobs rather than sleeping.
- **Regression tests** for renderer output and writer formats to prove the additive linear path did not alter normal
  rendering.
- Performance characteristics are tested by call counts/cache reuse and deterministic fake workers, not flaky wall-clock
  thresholds.

## 7. Deferred follow-ons enabled by this plan

- Automatic post-render effects stack and batch compositing of animation frames.
- Film grain, chromatic aberration, mask-to-SDF, and other higher-fidelity nodes; replacing approximate Defocus,
  Surface Blur, Denoise, and Curves implementations.
- Filmic/AgX-style view transforms, multi-layer EXR passes, and channel/pass inputs.
- Draft/proxy preview scaling with pixel-unit parameter metadata and proxy-safe save guarding.
- GPU compute, tile/ROI streaming, nested node groups, transform gizmos, node frames, and reroutes.
