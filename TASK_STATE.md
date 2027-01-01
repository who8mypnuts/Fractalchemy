# TASK_STATE — Fractalchemy (editor, animation, review cycles)

Branch: `master`; round 11 is committed phase by phase on top of `31cb317 baseline` (see Round 11 at the end).

## How to resume
```bash
cd /workspace/Fractalchemy
pip install -r requirements.txt                    # + pytest, pyflakes for development; py7zr for the import tool (7z packs)
python3 -m pytest -q --ignore=tests/test_variations.py   # ~8 min (GUI tests on the CPU engine; set QT_QPA_PLATFORM=offscreen)
python3 -m pytest -q tests/test_variations.py      # ~2 min: every formula on numpy *and* GLSL (llvmpipe)
python3 -m pyflakes fractalchemy tests main.py tools
python3 main.py
```
Nothing is committed: the working tree holds the editor / animation work on top of `3fbbded baseline`.

## Review loop (the clean-architecture / DRY / comments / tests pass over the uncommitted changes)
Rubric: architecture 40 (gate 34), DRY 30 (gate 25.5), comments 20 (gate 17), tests 10 (gate 8.5); exit ≥ 90.

### Cycle 1 — findings and repairs
| # | Critic | Severity | Subsystem | Finding / root cause | Correction |
|---|---|---|---|---|---|
| A1 | Architect | high | ui/editor_window | 917-line window mixing construction, 30 actions, triangle operations, a 25-branch command dispatcher | split: `editor_actions.py` (actions / toolbar / menus), `editor_operations.py` (`TransformOperations`: every triangle / transform edit, command table), window = coordination only (≈520 lines) |
| A2 | Architect | high | ui/animation_render_window | 707 lines, four classes | panels → `animation_render_panels.py`; window ≈ 230 lines |
| A4 | Architect + DRY | high | ui/render_window, ui/animation_render_window | identical job life cycle (start / pause / stop / clock / thread end / confirm_quit / closeEvent / layout) written twice | `ui/job_window.py: JobWindowBase`; both windows subclass it |
| A5 | DRY | medium | ui/animation_render_panels | progress panel re-implemented | `AnimationProgressPanel(RenderProgressPanel)` (caption label exposed, `file_link` helper) |
| A3 | Architect | medium | ui/editor_panels | reusable widget buried in the tabs module; widgets importing from ui | `widgets/palette_slider.py`; `palette_pixmap` moved to `widgets/images.py` (no ui → widgets → ui cycle) |
| A9 | Architect | low | ui/editor_preview | "EditorPreview" also serves the Animation window | renamed `ui/live_preview.py: LivePreview` |
| D1 | DRY | medium | ui/render_output_panel, animation panels | `_row` layout helper copied; format / depth combo code copied | `widgets/layouts.py: row`; `fill_format_combo / fill_depth_combo / sync_format_controls` in render_output_panel used by both |
| D2 | DRY | medium | editor / animation windows | two `_action` factories and four separator-loop menu builders | `widgets/actions.py: make_action, populate` |
| D3 | DRY | medium | tests | synthetic mouse helpers copied into two test modules | `conftest.mouse_press / mouse_move / mouse_release / mouse_drag` |
| D6 | DRY | low | editor operations | Shift / Ctrl step scaling written three times | `modifier_factor(coarse, fine)` |
| A6 | DRY | low | ui/editor_window | private `_blocked` class duplicating `widgets.silent.blocked` | removed |
| T1 | Tester | high | widgets/value_table, editor clipboard | `float("nan")` / `inf` accepted as weights / coordinates | non-finite input rejected (test) |
| T2 | Tester | medium | animation/format, model | undecodable file raised `UnicodeDecodeError` past the window; malformed keyframe entries crashed `from_dict` | caught as `AnimationParseError`; non-dict entries skipped, duplicate frames de-duplicated |
| T5 | Tester | medium | ui/live_preview | a `flame_provider` that raises killed the slot | caught and logged; preview clears (test) |
| T6 | Tester | low | ui/animation_document | `set_settings` accepted fps 0 / unknown modes | clamped / rejected |
| T4 | Tester | medium | widgets/timeline | zoom-out floor was a constant, not the fit (a long animation could shrink below fit; short ones could not reach it) | zooming out below fit snaps to fit (test) |
| C1 | Comments | medium | several | public methods without docstrings (`ValueTable` accessors, `LivePreview` state, window option setters) | added |

Tests added: `test_value_table_rejects_non_finite_input_and_supports_name_dragging`, `test_operations_helpers_modifier_factor_auto_zscale_and_clipboard_parsing`, `test_render_job_reports_a_failure_when_nothing_can_be_written`, `test_timeline_hit_testing_zoom_and_ticks`, `test_live_preview_survives_a_failing_flame_provider`.

Regression check (same tests before / after): editor 25 → 27 passed, animation 14 → 17 passed, render window 7 → 7, main window 19 → 19 — **improved**, nothing regressed.
Score after cycle 1 (self-assessed): architecture 33 / 40, DRY 25 / 30, comments 16 / 20, tests 8.5 / 10 = **82.5**.

### Cycle 2 — findings and repairs
| # | Critic | Severity | Subsystem | Finding / root cause | Correction |
|---|---|---|---|---|---|
| A10 | Architect | high | widgets/triangle_view | 830-line widget carrying the drag geometry (rotate / scale / snap maths) inside Qt event handlers — untestable without a widget | `fractal/triangle_drag.py` (pure: `DragState`, `DragSteps`, `begin_*_drag`, `drag`), the view only feeds points (≈700 lines) |
| A11 | Architect | high | ui/editor_panels | 888 lines, six tabs; three list tabs repeating search box + table + count + guard | `ui/editor_value_tabs.py` with a `TableTab` base (`rows()` / `hide_row()` hooks); `editor_panels.py` keeps the geometry / colour tabs (≈530 lines) |
| A12 | Architect | high | ui/animation_window | 658-line window with the settings form, the keyframe list and the playback clock inside | `ui/animation_panels.py` (`AnimationSettingsPanel`, `KeyframePanel`, signal-based), `ui/animation_playback.py` (`Playback`: wall-clock session); window ≈ 380 lines |
| D7 | DRY | medium | ui/editor_panels, editor_window, animation_window | the `_updating = True / try / finally` guard written nine times | `widgets.silent.updating()` context manager |
| D8 | DRY | low | ui/editor_value_tabs | Variations / Variables / Xaos each re-implementing refresh + filter + count | `TableTab.refresh / apply_filter` |
| C2 | Comments | medium | 13 modules | 90 public members without docstrings (properties, accessors, Qt-facing setters) | docstrings added everywhere (AST scan: none missing on public names) |
| T7 | Tester | medium | fractal/triangle_drag | drag maths had only end-to-end coverage through mouse events | `test_drag_maths_move_rotate_scale_and_snapping` (move / rotate / scale, Shift snapping, O with and without axis lock, refused zero scale) |

Regression check: editor 27 → 28 passed, animation 17 → 17, render window 7, main window 19, image panel 20, info panel 6 — **improved**.
Score after cycle 2: architecture 36 / 40, DRY 27 / 30, comments 18 / 20, tests 9 / 10 = **90**.

### Cycle 3 — findings and repairs
| # | Critic | Severity | Subsystem | Finding / root cause | Correction |
|---|---|---|---|---|---|
| A13 | Architect | medium | widgets/icons | the new glyphs were two 120- / 50-line `if / elif` painters inside the icon module; an unknown name silently gave a blank icon | `widgets/glyphs.py`: one small painter per glyph in a `GLYPHS` registry, `glyph_pixmap` raises `KeyError` for unknown names; `icons.editor_icon / animation_icon` are thin wrappers |
| A14 | Architect | medium | animation/render_job | a 40-line frame loop doing sampler set-up, rendering, saving and bookkeeping | `_aim_sampler` + `_render_frame` (one frame each) |
| A15 | Architect | low | ui/editor_panels | `TriangleTab._build` 90 lines with "# rotate row" style markers | `_corners_group / _operations_group / _pivot_group / _options_group` |
| D9 | DRY | low | animation/interpolate | three hand-rolled "union in first-seen order" loops and a nested donor search in `_align_variations` | `_ordered_union`, `_default_parameter`, `_by_distance` reused for xforms |
| D10 | DRY | low | widgets/value_table | modifier → step chain inline, a magic ×100 for integer rows | `drag_step()`, `INTEGER_DRAG_SCALE` |
| C3 | Comments | low | README | layout table named modules that no longer exist (`editor_preview`) | updated for the split modules |
| T8 | Tester | low | widgets/glyphs | glyph painters untested | every registered glyph paints something; unknown names raise (test) |

Regression check: editor 28 → 29 passed, animation 17 → 17 — **improved**; full suite rerun below.
Score after cycle 3: architecture 37 / 40, DRY 28 / 30, comments 18 / 20, tests 9 / 10 = **92**.

### Cycle 4 — findings and repairs
| # | Critic | Severity | Subsystem | Finding / root cause | Correction |
|---|---|---|---|---|---|
| A16 | Architect | low | animation/render, animation_render_panels | video formats were positional tuples read by index (`[2]`, `[4]`) | `VideoFormat` dataclass + `video_format(key)` |
| D11 | DRY | low | ui/render_window, ui/animation_render_window | `RateHint` alias defined twice | once, in `render/estimate.py` |
| D12 | DRY | low | widgets/timeline | tick candidates inline; the Shift-scroll amount an opaque expression | `TICK_STEPS`, `LABEL_SPACING_PX`, "a tenth of the view per notch" |
| C4 | Comments | low | ui/editor_actions, animation_window | `lambda` action shorthands carrying `noqa` | small inner `act()` functions |
| C5 | Comments | low | ui/editor_value_tabs, editor_panels, fractal_document | overriding hooks / structural edits without their own docstrings | added |
| T9 | Tester | — | — | no new behaviour this cycle; regression run only | full suite: see below |

Regression check: full suite (without `test_variations`) 344 → 346 passed, 1 skipped; `test_variations` 1135 passed — **improved / unchanged**, nothing regressed.
Final score (self-assessed): architecture 37 / 40 (92 %), DRY 28 / 30 (93 %), comments 18 / 20 (90 %), tests 9 / 10 (90 %) = **92 / 100**; every gate ≥ 85 %, no critical failures, pyflakes clean.

Known residue (not fixed, judged below the bar for this pass): the baseline modules the pass did not touch (`render/compiled.py`, `render/codegen.py`, `ui/fractal_viewport.py`, …) still have undocumented public one-liners; `widgets/triangle_view.py` (≈700 lines) mixes painting and hit-testing and could lose its painters to a helper; `AnimationWindow` and `EditorWindow` each re-implement `bring_to_front` (as the older Gradient Library does).

### Last successful commands
```
python3 -m pyflakes fractalchemy tests main.py tools          # clean
python3 -m pytest -q --ignore=tests/test_variations.py          # 346 passed, 1 skipped
python3 -m pytest -q tests/test_variations.py                    # 1135 passed
```

## What was done (this task)
The plugins under `samples/aposource/` (Apophysis 7X sources + ~540 distinct plugin DLLs, mostly 32-bit) are now
formulas of Fractalchemy. Design and reference: **docs/formulas.md** (read it first).

1. **Formula language + compiler** (`fractalchemy/formulas/lang/`): Apophysis plugin C dialect → typed AST →
   vectorised numpy (masked control flow, per-point loops, 32-bit ints, C semantics) **and** GLSL. Supports
   helpers (inlined for numpy, real functions for GLSL), pointer out-params, arrays, switch, complex numbers,
   nested GNU-C functions (closures), `#include "sibling.h"`, stateful plugins (private orbit re-run
   `ORBIT_STEPS` times), prepare-filled tables (through the parameter texture), constant tables.
2. **Engine**: points carry z; Apophysis transform order (pre_ → normal → post_), `var_color` direct colour,
   3D camera (`render/projection.py`, numpy + GLSL), `Camera.pitch/yaw/perspective/zpos/dof`, `XForm.var_color`,
   `.flame` read/write of `cam_*` / `var_color`, `.fa` carries them. GPU state = (x, y, z, c) + xform + seed.
   Service falls back to the CPU engine for a flame whose GLSL the driver rejects.
3. **Registry** (`fractal/variations.py`): `Variation` gained kind / z / dc / style / prepare / param_info /
   origin / tables; full parameter names; lazy-loading registry (`formulas.load_all()` on first use);
   `parameter_owner()` lets the flame reader classify parameters whose names differ from the variation's.
4. **Library** (`fractalchemy/formulas/library/`, 566 formulas, each file carries provenance + licence header):
   `apophysis7x/` (Apophysis 7X sources), `plugins/` (community sources), `ports/` (hand ports: falloff2/3
   families, pre_xfalloff2, octapol, randCubes, crackle + shared `noiseb.h` / `voronoi.h`), `reconstructed/`
   (229 DLL-only plugins recovered with `tools/apo_decompile.py`), plus native `builtin/flam3.py`
   (classics + Apophysis XForm.pas built-ins incl. real z handling) and `apophysis_depth.py` (the built-ins'
   `FPz += vvar*FTz` rule). Hand-written from Pascal: julia3D, julia3Dz, curl3D, waves2 (3D).
5. **Tools**: `tools/import_apo_plugins.py` (scan sources/archives → assemble → patch → compile → verify →
   write; `PATCHES` dict for broken sources), `tools/apo_decompile.py` (symbolic x87/SSE2 executor:
   layout discovery from Init functions, VarInfo table, imports/thunks, jump tables, path pruning, random01
   and x87 exp/log idioms, function-pointer members, VarInfo tables filled by static constructors (2018
   SDK builds), affine `TM(a..f)` members of the Aposhack-pack SDK layout, `--batch`/`--refresh`),
   `tools/pemeta.py`.
6. **UI**: *Help ▸ Formulas…* (`ui/formula_browser.py`): searchable catalogue grouped by origin, parameter
   details, load errors, user folder path (`select(name)` jumps to one). Status bar still lists ignored unknown
   variations. **Info tab** (`ui/info_panel.py`, first tab of the settings panel, before *Render*): property
   tree of the loaded fractal — file/entry/format, size + camera (3D rows), transforms (weight share, colour,
   variations + parameters, affine/post/xaos), distinct formulas with facts (double-click → formula browser),
   colouring + palette strip, last render stats. Fed by `MainWindow` from the document's signals and
   `viewport.render_progress`; the chosen tab persists (`panel/tab`). **Image tab** (`ui/image_panel.py`,
   was *Render*): Preview (passes/quality), Camera (zoom `FloatRow` slider+spin around the centre, pan
   arrows via `FractalDocument.pan` in screen axes, centre x/y, rotation), 3D camera (pitch/yaw in degrees,
   perspective, zpos, dof → `Camera` fields, real 3D in both engines), Colouring (brightness, gamma,
   threshold, vibrancy, background `ColorButton` + live `ColorPickerDialog`); per-group ↻ revert to the
   loaded values (`document.original`). `FractalDocument` gained `coloring_changed`, `modified_changed`,
   `set_camera_3d`, `set_coloring`, `pan`, `revert_*`, `mark_saved`; *File ▸ Save Fractal* (`Ctrl+S`) writes
   the flame back with `fractal_format_for(path).replace` (own writes are ignored by the file watcher).
   `FractalViewport.render_camera()` now carries the 3D fields (3D flames rendered flat in the viewport before).
   `samples/sample flames/flamepack1.flame` (27 flames incl. the 3D "3d musk sphere") added; all supported.
7. **Tests**: `test_formula_lang.py` (compiler features), `test_formulas_loader.py` (user folders, override,
   cache, errors), `test_variations.py` now runs every registered formula through both engines (one of twelve
   points may differ: float32 discontinuities), engine 3D/DC/pre-post tests, flame 3D attribute round trip,
   formula browser test, `test_info_panel.py` (6), `test_image_panel.py` (8: document setters, pan geometry,
   FloatRow, panel ↔ document, save round trip, preview options, undo/paste, curves, file flows, opened-file area), `test_random_batch.py` (6). **1376 passed** at the
   last full run.

Also fixed: the `.flame` reader treated `modulus` / `modulus_x` / `modulus_y` as transform attributes (a
baseline assumption); they are the `modulus` plugin, which is now in the library — flames using it rendered
black before.

8. **Preview quality** (no denoising): histogram = supersampled buckets + gutter (`RenderSettings.bucket_size`,
   `render/filtering.py` = Apophysis `CreateFilter`), tone map in two stages (per-bucket log scale →
   kernel gather → gamma; `SCALE_GLSL` + `TONEMAP_GLSL`, numpy `tonemap(hist, params, os, radius, size)`);
   continuous refinement (`refine_to`, doubling passes, `RenderStats.samples_target/refining/quality`),
   `RenderService` pauses/resumes pre-empted jobs (`_paused`, `PRIORITY_REFINE`); Apophysis zoom rule
   (`for_zoom`, `density_scale`); `within_bucket_limit` memory guard; Image tab ▸ Preview has Oversample /
   Filter / Keep refining (persisted: `preview/oversample|filter|refine_to`); status bar shows `q`.
   `Flame.oversample/filter_radius` round-trip the file's own hints. Tests run with `PREVIEW_REFINE_TO = 0`
   (conftest) so GUI renders finish quickly; `test_render.py` covers refinement + yielding.

9. **Image tab round 2**: `Camera.pitch_y` (tilt about the vertical axis; full 3×3 matrix in `projection.py`
   numpy + GLSL; `cam_pitch_y` in .flame, `pitch_y` in .fa); contrast control; "Coloring"; pan arrows move
   0.1 / Shift 1 / Ctrl 0.01 fractal units (`FractalDocument.pan_units`, `ImagePanel.pan_step`); tone curves
   (`fractal/curves.py` model + monotone cubic, `widgets/curve_editor.py`, tonemap LUTs numpy + GLSL,
   `fa_curves` attribute, Apophysis `curves` import); undo/redo (`FractalDocument._record` with 1 s
   coalescing, `flame_restored`, `undo_changed`); Save / Save As ▾ (`ui/fractal_file_actions.py`: replace /
   append / new file / into file, background writes, `file_written`), Copy / Paste Parameters
   (`formats.flame_to_text/flame_from_text`: .fa JSON, `<flame>` XML, Chaotica world); viewer-bar **Detail**
   (since removed — the Guides button took its place, see 13); progress bar in permille (int32 overflow at zoom); GPU shader build
   failures dump sources + log to `cache_dir()/glsl-failures` (`ShaderBuildError`).

10. **Toolbar icons** (`widgets/icons.py: action_icon`: theme icons when the platform has them, painted
    look-alikes otherwise; Save As shares the save icon + menu arrow) and the **opened-file area**: `Kind.SEPARATOR`,
    `LibraryItem.temporary` (part of the model key), `LibraryModel.set_open_file/open_file`, tree delegate paints
    the line, `LibraryWatcher.watch_file` + `loose_file_changed`, `LibraryController.show_file/rescan_open_file`
    (`rescan_containing` covers it), `MainWindow.open_file_path`; Save As into a file outside the library shows it there.

11. **Random Batch** (`fractal/random_flame.py`: Apophysis `RandomFlame` recipes, `RandomVariation`, area /
    equal weights, blow-up rejection, `frame_camera` from a short CPU iteration, random gradient via `reroll`;
    `ui/random_batch_window.py`: registry list with check boxes, debounced filter, check/uncheck listed, count,
    transform range, background generation, QSettings `random/*`). Generated flames live in memory:
    `LibraryItem.virtual`, `LibraryModel.set_open_file(..., virtual=True)` / `open_file_is_virtual`,
    `LibraryController.show_virtual`, `ThumbnailProvider.set_virtual`, `MainWindow.show_random_batch /
    show_batch_entry` (heading "Randomly Generated" in the temporary area; context menu = Open only; no drag).
    Icons: `action_icon("save-as")` (diskette + pencil), `action_icon("random")` (die).

12. **Script Editor** (*Windows ▸ Script Editor*, `F8`, toolbar button; `actionScriptEditor` in `main_window.ui`,
    `MainWindow.script_editor` created lazily and hidden on close). Qt-free engine in `fractalchemy/scripting/`:
    `api.py` (`ScriptContext.namespace()`: `flame`, `transforms` / `transform` (live active-transform view), `camera`,
    `gradient`, `xaos`, `coloring` helpers + functions + Apophysis aliases; `ScriptHost` callbacks for output /
    prompts / `update()`; `ScriptError`, `ScriptStopped(BaseException)`), `runner.py` (`run_script`: compile, exec
    with a `sys.settrace` stop check on script frames only, `ScriptResult` / `ScriptErrorInfo` with the script line),
    `docs.py` (`GLOBALS` / `TYPES` / `CATEGORIES` / `options()` / `GUIDE` — the reference database; the tests check
    it against the real API), `completion.py` (`complete()` / `context()`: chain resolution through the docs,
    locals inferred from assignments / for-loops / `for_each_transform` lambdas, option lists inside strings and
    subscripts, keyword arguments), `generate.py` (`flame_to_script`), `templates.py` (`builtin_templates/*.py` with
    `# @name / @category / @description` headers; user templates as `.py` files in `user_script_dir()/templates`).
    UI: `widgets/code_editor.py` (`CodeEditor`: line numbers, `PythonHighlighter`, `CompletionPopup` = tool-tip
    window + doc box, editing keys), `ui/script_runner.py` (`ScriptRunner`: worker thread, blocking request /
    `reply()` protocol, `stop()`), `ui/script_drawer.py` (`ScriptDrawer` tabs: `ContextTab`, `ReferenceTab`,
    `InfoTab`, `TemplatesTab`), `ui/script_editor_window.py` (`ScriptEditorWindow`: toolbar / menus, `FindBar`,
    `OutputPanel`, run / stop / revert / check / Flame → Script / templates, QSettings `script/*`).
    `CollapsibleSplitter(collapse_last=True)` makes a two-pane splitter collapse its right pane (the drawer).
    `FractalDocument.apply_script(flame, run)`: one undo step per run (intermediate `update()` calls share it).
    Fixes on the way: the viewport now re-renders on `flame_restored` (undo / redo / paste did not re-render
    before), `random_flame.sample_points` imported the renamed `_Worker` (now `PointPopulation`), so
    `frame_camera` — Random Batch framing and `camera.fit()` — works again. `docs/scripting.md` is generated by
    `tools/scripting_reference.py`. Tests: `tests/test_scripting.py` (23).

13. **Viewer bar**: the *Detail* (Full / ½ / ¼) dropdown and `FractalViewport.render_scale` are gone. **Guides**
    (`ViewerBar.guides_button`, a checkable tool button with a menu of `GUIDE_KINDS`: thirds / golden / center;
    `guides_changed(bool, kinds)`, `set_guides`, `guide_kinds()`) overlay composition lines on the whole image:
    `FractalViewport.set_guides` / `guide_lines()` / `_paint_guides` (`GUIDE_FRACTIONS`, a dark halo under each
    line). *View ▸ Show Guides* (`actionShowGuides`, `Ctrl+G`) mirrors the button; QSettings `viewer/guides`,
    `viewer/guide_kinds`.

14. The Image tab's **Y pitch** row is gone (it was Fractalchemy's own `cam_pitch_y`, of little visible use); the
    `Camera.pitch_y` field, its file round-trip and the scripting API's `camera.pitch_y` stay (round 11 re-examined this and
    kept it on request: the 3D Editor's *Camera ▸ Tilt* row still edits it).

15. **Transform Editor** (Apophysis's editor; *Windows ▸ Transform Editor*, `F4`, toolbar). Model: `XForm.pre`
    (the third affine, applied before `coefs`; `has_pre`, `combined_coefs`, `compose_affine`; `.flame` attribute
    `pre_affine`, `.fa` key `pre`; Chaotica export folds it), both engines apply it (`CompiledXForm.pre_affine`,
    `cpu_engine.apply_xform`, `codegen._xform_function`, identical output to the composed affine — tested CPU and
    GPU). `fractal/triangles.py` (affine ⇄ X/O/Y triangle in editor space = y up; move / rotate / scale / flip /
    snap / reset ops; hit tests), `fractal/xform_ops.py` (add / duplicate / link / delete with xaos rows kept
    consistent, final on/off, area weights). `FractalDocument`: `xform()`, `edit_xform` (undoable, coalescing,
    `sticky` for drags), `set_affine / set_xform_fields / set_variation / clear_variations / set_param / set_chaos /
    set_all_chaos / add_xform / duplicate_xform / add_linked_xform / delete_xform / set_final_enabled /
    area_weights / replace_flame_parameters`, signals `xform_changed(index | None, what)` and `transforms_changed`.
    UI: `widgets/triangle_view.py` (the canvas: modes, pivot, edges, helpers, keys, context menu),
    `widgets/value_table.py` (name / value table with Apophysis's drag-the-name editing), `ui/editor_context.py`
    (selection + affine mode `pre` / `coefs` / `post`), `ui/editor_panels.py` (Variations / Variables / Xaos /
    Triangle / Transform / Colors tabs), `ui/live_preview.py` (throttled mini preview at `PRIORITY_EDITOR`),
    `ui/editor_window.py` (toolbar, the three mode buttons styled with `config.HIGHLIGHT_COLOR`, menus, settings).
    The viewport debounces transform edits (`EDIT_RENDER_DELAY_MS`, cancels the running render) and now also
    re-renders on `flame_restored` (undo / redo / paste did not re-render before). `config`: `HIGHLIGHT_COLOR`,
    `EDIT_RENDER_DELAY_MS`, `EDITOR_PREVIEW_*`. Icons: `editor_icon(name)`. Tests: `tests/test_editor.py` (19).
    `tests/conftest.py` skips `samples/apophysis-7x/` (the Apophysis source tree) like `aposource`.
    Round 2: Apophysis's **variation preview** (`render/xform_preview.py`: grid ±range at density·5 per unit
    through `apply_xform` `depth` times; `TriangleView.set_variation_preview` plots the dots through numpy into
    an image; toolbar `act_var_preview` / key `V`; sliders on the Colors tab; QSettings `editor/var_preview*`),
    and the preview **quality levels** as `QualityLevel`s (`ui/live_preview.py`: Low 2 spp, Medium 5 spp +
    oversample 2 / filter 0.5, High 15 spp, 2 passes; `quality_level()` maps names / numbers; the box is 380×240).

16. **Animation** (*Windows ▸ Animation*, `F9`, toolbar). `fractalchemy/animation/`: `model.py` (`Keyframe`,
    `Animation`: fps / total_frames / interpolation linear|smooth|hold / easing / loop / keyframes / render dict;
    set / move / remove keyframes, `flame_at`), `interpolate.py` (`blend_plan` → keyframe weights: linear, uniform
    Catmull-Rom with clamped or looped ends, hold; `align_flames` pads transforms at weight 0, unions variations
    and parameters, final everywhere if anywhere, palettes resampled; `blend_flames` mixes every number, dominant
    keyframe for names / size / curves), `format.py` (`.faanim` JSON: `fractalchemy-animation` v1), `render.py`
    (`AnimationRenderSettings` wrapping `FinalRenderSettings` + folder / base name / range / step / skip existing /
    video options; `ffmpeg_command`, `video_problems`, `ffmpeg_path`), `render_job.py` (`AnimationRenderJob`
    QThread: one sampler reused through `Sampler.set_flame` — new `"flame"` worker command in `cpu_workers`,
    `GpuSampler.set_flame`; `FinalRenderer(sampler=…)` reuses it — frames saved with `output.save_image`, then
    ffmpeg via subprocess; progress / outcome dataclasses). UI: `ui/animation_document.py` (AnimationDocument),
    `widgets/timeline.py` (ruler, diamonds, playhead, scrub / drag / zoom), `ui/animation_window.py` (toolbar,
    preview = `LivePreview` with a `flame_provider`, wall-clock playback with frame dropping, keyframe list,
    settings; clicking a keyframe calls `MainWindow.show_flame`), `ui/animation_render_window.py` (SizePanel +
    QualityPanel reused, `AnimationOutputPanel`, `VideoPanel`, `AnimationProgressPanel`; settings in QSettings
    `animation_render/settings` and in the `.faanim` `render` key). Icons: `animation_icon()`, `editor_icon("anim-*")`.
    `SizePanel.preview_label` lets the first preset read "Keyframe size". Tests: `tests/test_animation.py` (14).

## Known gaps / next steps
* Not available (see `tools/apo_decompile.py --batch` report): DLL-only plugins with loops (tile, tile_hyp,
  tile_plane, hy2, disc2square, fibonacci_blur, bubbleT3D, pre/post_hexcrop, jac_cn/dn/sn/elk, swirl3sin,
  tailblur), prepare-filled array
  members read by index (rod, spherigon, tri_boarders2, hexaplay3D, hexnix3D), `dc_image` (needs image I/O),
  Knot/Nabla (generated megasources), gamma (lgamma in GLSL), mandel2/pRose3D (path explosion), some 64-bit-only
  DLLs (LazySensen, invpolar: RIP-relative SSE code not finished), chunk/pre_chunk (2-of-12 boundary points).
  The decompiler would need structured loop reconstruction for the first group.
* CPU speed of a few compiled formulas is low (crackle ~20 µs/point, eMod ~3 µs/point): both branches of every
  divergent `if` are evaluated; the GPU path is fine.
* Random Batch parameters stay at defaults (symmetry options were added in round 13).
* Script Editor: `update(wait=True)` waits for the first render pass or 2.5 s (Record, live parameters, the console: round 13).
* Animation: interpolation is by index (transform 1 blends with transform 1); there is no per-keyframe easing, no
  motion blur, and the timeline has no undo. Rotation of affines interpolates the coefficients (flam3's
  linear mode), not angles — a 180° turn passes through a collapsed triangle.
* Transform Editor: (grips and enforced parameter ranges arrived in round 13) the pre affine is an editing convenience (it
  composes with the normal affine), so it adds no new shapes — placing it after the `pre_` variations instead
  would (one-line change in `apply_xform` / `_xform_function`).
* *Save* rewrites the `<flame>` element from the model, so attributes we do not model (`plotmode`, `animate`,
  motion, `estimator_*`) are dropped from that entry. Colouring / curve edits re-tone the kept histogram in the main
  viewport (round 13); the Render Image window still renders afresh (a "develop after render" feature would need the
  tiles' histograms kept).
* The user reports rare GPU shader build failures (crackle, edisc) on their driver that fall back to the CPU;
  not reproducible on llvmpipe (40 random crackle/edisc flames compiled) — the diagnostics file is the next step.
* On software OpenGL (llvmpipe, as in the test sandbox) refinement to q 500 takes minutes; on a real GPU
  seconds. The GPU plot pass is one draw of `PREVIEW_POINTS` points per iteration — batching several
  iterations per draw would cut driver overhead further if throughput matters.
* `samples/aposource/` is still the raw input (not scanned by the tests); it can be dropped once no longer wanted.

## Previous task log
The review-and-hardening history of the gradient editor / viewer (cycles 0–4, rename, viewer controls) is in git
history (`git show 13a9126:TASK_STATE.md`).


## Formula Editor (added after the review cycles)
*Windows ▸ Formula Editor* (`F10`, toolbar: the *ƒv* sheet). Write a formula in the plugin dialect and see it work live.

* `formulas/workbench.py` (Qt-free): the reserved registry slot `SCRATCH_NAME = "(formula editor)"` — not a C identifier,
  so no real formula can clash and `variations.catalogue()` (new; every listing site uses it) leaves it out —
  `compile_formula`, `register_scratch`, `source_of` (a `.c` file's text, or a dialect skeleton carrying a native
  built-in's numpy + GLSL), `new_formula_text` (the boilerplate), `prepared_xform` (a `pre_` / `post_` formula gets
  `linear` beside it at render time, so the document's flame is never touched), `error_line`.
* `ui/formula_session.py`: `FormulaSession` — the text, name, file and origin of the formula being edited, the debounced
  background compile (`run_in_background`, stale results dropped, last good variation kept in the slot while the text
  is broken), `save()` (the user's folder, registered at once under the real name), `delete()` (file + `load_all(force)`),
  drafts for QSettings.
* `ui/formula_editor_window.py`: its own `FractalDocument` (undo / redo) + `EditorContext` + `TransformOperations`
  (`FixedSteps`, new in `editor_operations`) + `TriangleView` with the variation preview on; `LivePreview` with a
  `flame_provider`; `FormulaCodeEditor`; `FormulaListPanel` (search, *New formula*); `GradientBar` (click → the
  gradient goes to the Gradient Library, which recolours the main fractal too; from then on its edits follow);
  `FormulaVariablesTab` (the scratch slot shown under the formula's name). Actions / toolbars / menus / context menu
  in `ui/formula_editor_actions.py`.
* `widgets/base_code_editor.py`: the language-independent editor (line numbers, error mark, find / replace, line edits)
  split out of `code_editor.py`; `CodeEditor` (Python) and `widgets/formula_code_editor.py` (C dialect highlighting from
  `lang/builtins.py`) subclass it; `FindBar` moved to `widgets/find_bar.py`.
* `LivePreview`: the last pass no longer releases the slot (the following `job_finished` does) — releasing twice let a
  pending change start a render that was then marked as not in flight.
* `FractalDocument.add_xform(xform=None)` / `xform_ops.add_xform(flame, xform=None)` take a prepared transform.
* Tests: `tests/test_formula_editor.py` (9).

### Formula Editor, round 2 (read-only policy + conveniences; JWildfire survey)
* **Policy**: `workbench.bundled_origin()` / `is_bundled_path()`; `FormulaSession.save()` raises `FormulaNameTaken` for a
  bundled / built-in name or a target inside the package; `own_file` never points into the package; the window offers
  `name_mine` (rename of `APO_PLUGIN` + variable prefixes, `authoring.rename_formula`) on Save, *Duplicate as my own*,
  *Rename…*, *Revert to saved*. Save compiles synchronously when the build is stale so the registry matches the file.
* **authoring.py**: six templates, snippets, `add_variable` (struct + `APO_VARIABLES`), `derived_name`, test rigs, gradient
  presets / random. **completion.py**: dialect catalogue + `complete()` (Tab / Ctrl+Space / auto). **verify.py**: the
  numpy-vs-GLSL harness moved out of `tests/test_variations.py` (+ `probe`); the Probe tab runs it on a standalone GL
  context on the thread pool.
* **Widgets**: `BaseCodeEditor` now owns the completion machinery (pluggable `completer`, `auto_complete_trigger`);
  `CompletionPopup` in its own module; `TriangleView.set_variation_preview(…, inputs=)` draws the input grid faintly.
* **Panels**: `formula_editor_panels.py` (PreviewOptions sliders, VariableTools reset / randomise / sweep, VariableDialog,
  GradientPresetsButton), `formula_drawer.py` (Reference: guide / names / this formula; Compiler output; Probe + check),
  `formula_list_panel.py` (origin / kind filters, favourites, authors from headers). Window: compare preview (original
  slot `ORIGINAL_NAME`), test rigs, use current fractal / send to main, recent list, user-folder watcher, side panel and
  drawer toggles, quality menu, view / selection persistence, GPU-fallback note.
* `proposed_variations.md`: the JWildfire survey (1 010 variations scanned, 634 missing, grouped with portability notes).
* Tests: `tests/test_formula_editor.py` (16).

### Round 3: JWildfire import, origin colours, logo
* `tools/jwf_translate.py` (Java variation class → dialect, token-level; refuses what cannot be expressed with a reason)
  and `tools/import_jwf_variations.py` (translate → compile → numpy-vs-GLSL verify → `library/jwildfire/`, report in
  `docs/jwildfire_import.md`): 253 of 1 027 imported, 312 already in the library, 462 not translatable (vec2 / Complex /
  state / Random / resources / run-time code / specialised base classes). Registry: 818 formulas; `test_variations`
  covers them all.
* `ui/formula_origins.py`: built-in / apophysis / jwildfire / user, each a light background + dark text; used by the
  Formula Editor's list (sortable columns), the formula browser (new JWildfire group) and the Transform Editor's
  Variations tab (`ValueRow.background`).
* Formula Editor: "Normal (linear)" second template; the variation-preview options folded into a `CollapsibleSection`.
* `widgets/logo.py` + `docs/logo.md` + `docs/logo/*.png`: the proposed mark (flask + golden-ratio spiral in flame colours);
  not wired as the window icon yet.
* Tests: `tests/test_jwf_import.py` (3), formula-editor tests extended.

### Round 4: the logo in the program; the 3D Editor plan
* `widgets/logo.py` gained `VARIANTS` (main / mono / squares / round / triangles); `main.py` sets `logo_icon()` on the application,
  `MainWindow` on itself, the About box shows `wordmark_pixmap()`. `tools/render_logo.py` renders everything at 1024 px into
  `logo/` (transparent / on white / on dark, wordmarks, contact sheet). `docs/logo.md` updated.
* `docs/3d-editor-plan.md`: the design of the 3D Editor (solid rendering, meshing + exports, Xenodream-style instancing, lights /
  HDRI), grounded in JWildfire's solidrender / meshgen code; phased delivery and open questions. No code yet.

### Round 5: the 3D Editor, phase 1 (solid rendering)
* `scene3d/`: `Scene3D` (flame copy, `Material` per transform, `DistantLight`s, `Environment`, `SolidSettings` incl.
  `min_hits` density threshold, `materials_for`), `format.py` (`.fa3d` JSON round trip, `Scene3DFormatError`).
* `solid/` (numpy): `View` (the flame's 3D camera as a view transform; view space has z towards the camera, depth = −z),
  `GBuffer` (nearest sample per supersampled pixel + hit count, `thresholded`), `ShadowMap` (orthographic grid along the
  light, MIN depth; splat and lookup both use the floor cell), `shading` (normals from neighbour cross products with a
  depth-span discontinuity limit, box-blur smoothing, hemisphere SSAO, Blinn-Phong with light wrap, PCF shadows, fog,
  exposure, sRGB), `SolidCpuJob` (one `SolidPopulation` per thread, merge, shade). `render/gpu_solid.py`: the same as
  OpenGL passes (G-buffer plot with depth test, additive hit count, MIN-blended shadow maps, normals / shade / downsample
  fragment shaders; sampler arrays indexed through a `switch`, uniform arrays written as bytes). Engines dispatch on
  `RenderSettings.solid`; `codegen.generate_solid()` builds the plot shader (modes: camera / shadow / count).
  `CompiledXForm.build` now resolves aliases (`linear3D`) like the file loaders do.
* `ui/three_d/`: `Scene3DDocument` (snapshot undo with merge keys; `scene_replaced` vs `scene_restored`), `Viewport3D`
  (RenderService key, half-size single-pass renders while dragging, orbit / pan / zoom / perspective, home camera,
  `up_to_date`), panels (Render / Camera / Materials / Lights / Environment; FloatRow merge keys, slider release ends the
  step), `ThreeDWindow` (toolbar, tabs, status bar, `.fa3d` New / Open / Save, Use main / Follow (debounced, camera kept)
  / Send, persistence of layout + scene), `SolidRenderWindow` (`JobWindowBase` + SizePanel / OutputPanel, `SolidRenderJob`
  thread with its own engine). Main window: `actionThreeDEditor` (F11, toolbar cube), lazy `three_d_editor`, quit check.
  Glyphs: three-d, pull/push-fractal, follow, render-3d, reset-view, points.
* Tests: `tests/test_solid.py` (15: model / file, geometry, CPU job, GPU vs CPU on the same G-buffer, service, the window,
  files + persistence, the render to file). README section "3D Editor window"; plan §11 marks phase 1 done.

### Round 6: the 3D Editor, phase 2 (meshing and export)
* `solid/capture.py` (orbit points on threads, deterministic), `voxelize.py` (density + colour grids, scipy.ndimage filters,
  normalisation, log histogram), `isosurface.py` (**surface nets** instead of marching cubes; `resolve_ambiguities` fills diagonal
  2×2 voxel patterns so edges stay manifold; vertices at the mean edge crossing; colours trilinear), `mesh.py` (`Mesh`, weld,
  components, `oriented`, boundary loops with figure-of-eight splitting, `fill_holes`, Taubin, **`quadric_decimate`**: batched
  independent-set edge collapse with link condition, flip test with midpoint retry, cost bands + random order; `MeshReport`,
  `clean()` levels, `remesh()`, `thin_wall_estimate` lower bound), `uv.py` (box / spherical / cylindrical / xatlas, texture bake),
  `mesh_preview.py` (points sampled on faces with interpolated normals → G-buffer with a normal channel → `shade`; palette
  quantisation to the flame's palette; `GBuffer.fill_gaps`), `pipeline.py` (`capture_stage` cached by `VoxelStage.matches`,
  `build_mesh`, `export_result`, `report_markdown`), `io/` (OBJ+MTL, STL, PLY, GLB, USD via usd-core or text, Blender script,
  `read_mesh`). Model: `MeshSettings`, `ExportSettings` in `Scene3D` / `.fa3d`.
* UI: `three_d/jobs.py` (MeshJob / ExportJob / MeshPreviewJob), `mesh_panels.py` (MeshPanel with `DensityHistogram`, ExportPanel),
  document `mesh_result` / `voxel_stage` + `mesh_changed`, viewport *mesh* display (oversample 1, ~3 samples per pixel), window
  wiring (Generate / Cancel / Export, status, quit waits for jobs). Render panel gained the *Mesh* display.
* Fixed a real race: `variations._Registry.ensure_loaded` let a second thread read a half-loaded registry (a flame compiled on
  the render thread while the mesh thread compiled too lost `linear3D`); now an RLock with the loader marking its own thread.
* `ambient_occlusion` works on the hit pixels only (same result, less work). Tests: `tests/test_mesh.py` (17).

### Round 7: the 3D Editor, phase 3 (Holon IFS)
* Model: `MeshAsset` (primitive / file / fractal; run-time `mesh`), `Instancer` (asset, source main / own `flame`, chaos / tree, depth,
  frame mode, size rules, colour mode, material, seed), `SolidSettings.show_fractal`; `Scene3D.render_materials(transform_count)`
  (transforms first, then the instancers' — `Instancer.render_material()` follows the colour mode), `instancer_material_index`,
  `visible_instancers`; all in `.fa3d`.
* `solid/holon.py`: `apply_with_jacobian` (central differences, same RNG stream both sides), `polar_decompose`, `rotation_to_quaternion`,
  `_FramePopulation`, `chaos_instances` (frames reset every `depth` steps), `tree_instances` (levels all / leaves, cap), `InstanceSet`
  (`sized`, `transforms`, `quaternions`), `primitive()` (icosphere, cube, torus, tetrahedron, icosahedron, cylinder), `instance_points`
  (area-weighted surface samples), `bake_instances`, `affine3d_xform` / `read_affine3d` (3D affine as `linear3D + zscale + ztranslate +
  post_rotate_x/y` — the post rotations turn by −weight·90°), `default_own_ifs`, `scene_instance_cloud` with a content-keyed cache.
* Renderers: CPU job splats the instance cloud (with normals; `INSTANCE_COUNT` hits) into the G-buffer and shadow maps at prepare,
  `GBuffer.merge` zeroes given normals where the fractal wins, `shade` mixes given and derived normals; GPU job uploads the cloud
  to a VBO and draws it once with `codegen.instance_plot_shader()` (modes camera / shadow / count). `show_fractal` skips the fractal.
* Exports: `usd.write_usd_instances` / `read_usd_instances` (PointInstancer, quath orientations), `gltf.write_glb_instances` /
  `read_gltf_instances` (`EXT_mesh_gpu_instancing`), `blender.write_blender_instances` (script + `_instances.json`, Geometry Nodes
  Instance on Points, Euler XYZ from quaternions), `pipeline.export_instances` (instanced or baked, mm scaling, report).
* UI: `instances_panel.py` (assets, instancers, own-IFS table), document methods for assets / instancers / own transforms (meshes
  survive undo through a cache), Export tab subject (mesh / instances / baked), ExportJob dispatch. Tests: `tests/test_holon.py` (9).

### Round 8: the 3D Editor, phase 4 (environments and polish)
* `solid/hdri.py`: `read_hdr` (RGBE, RLE), `read_exr` (scanline; none / ZIP / ZIPS; half / float / uint; the inverse of
  `render/exr.py`), `read_image_linear` (Pillow LDR → linear), `write_hdr` (flat RGBE, for tests), `EnvironmentMap` (working size
  512, prefiltered levels by Gaussian blur + halving, SH9 projection, `sample` with fractional level and rotation about z,
  `irradiance`, `key_lights` — brightest regions with energy claimed progressively), `load_environment` cache, `environment_for`.
* Model: `Environment.hdri_rotation / hdri_strength / hdri_blur / hdri_background`. CPU `shade`: IBL (SH irradiance × ambient,
  prefiltered reflection by `shininess_to_roughness`) and `hdri_background` along per-pixel camera rays (`background_directions`;
  an orthographic camera borrows `BACKGROUND_PERSPECTIVE`). GPU: the same in `SHADE_GLSL` (`equirect`, `sh_irradiance`,
  `background_color`), a mip-mapped RGB16F texture per map cached on the engine, `u_view_to_world = R(rot)ᵀ · m`.
* Environment panel: Choose HDRI / Clear, thumbnail (Reinhard), rotation / light / blur, HDRI-as-background, *Extract key lights*
  (`Scene3DDocument.add_key_lights`: world → view directions through the camera matrix; the first light casts shadows).
* `solid/mesh_formula.py`: `mesh_<asset>` generated dialect source (triangle + CDF tables as `static const`, fixed-depth binary
  search, barycentric sample), registered through the formula compiler and saved to the user folder; Instances tab *Use as formula*
  → `ThreeDWindow.formulas_changed` → `MainWindow._on_formulas_changed`.
* Library: twelve SDF primitives hand-written in the dialect (`library/jwildfire/*3D.c`), stray samples sent far off frame.
* Tests: `tests/test_environment.py` (9). Registry now 846 formulas.

### Round 9: the viewport mist, and the plan's leftovers
* **Bug**: the GPU solid renderer marked empty G-buffer pixels with a clear alpha of −1 and shadow maps with a clear of 1e30;
  drivers that clamp `glClearColor` to [0, 1] (llvmpipe does not, real GPUs often do) then treated every pixel as a surface at
  the origin — a uniform grey-white mist. Now the G-buffer alpha is `code + 1` (0 = empty, clear 0) and shadow depths are
  normalised to 0..1 (`ShadowMap.along_min / along_scale`, clear 1.0, bias in normalised units). Same-G-buffer GPU/CPU test kept.
* Point lights (`DistantLight.kind / position / radius`, `is_point`, `casts_shadows`; both shaders; Lights panel kind / position /
  radius; Blender scripts emit POINT lamps). The flame's tone curves apply to solid renders (CPU after sRGB, GPU in the
  downsample pass with the 2D tonemap's curves texture).
* Library: `affine3D` / `pre_affine3D` / `post_affine3D` (matches Rz·Ry·Rx · scale exactly), `post_mandelbulb3d_crop`,
  `post_mandelbox3d_crop`, `post_aexion_crop`; the SDF primitives now add nothing on failure (no far-off trails).
* `holon.dla_grid` (vectorised lattice DLA, 256 walkers at once) + `dla_mesh`; `primitive("dla", detail)`.
* `mesh.self_intersections` (grid-bucketed nearby pairs, Möller–Trumbore edge-vs-triangle both ways, sampled) in `MeshReport`
  (`self_intersections`, `pairs_checked`; counts against `printable` and the recommendation).
* Tests: `tests/test_environment.py` now 12.

### Round 10: the Fragments window (Fragmentarium / FragM inside Fractalchemy)
Plan: `plans/fragments-plan.md` (six phases; all implemented, with the deviations listed in `docs/fragments.md` *What differs
from FragM*). User guide + language reference: `docs/fragments.md`; README section *Fragments window*.
* **Core** (`fractalchemy/fragments/`, Qt-free): `preprocessor` (a literal port of FragM's, line map), `parameters` / `state`
  (widgets' model, locks, settings text, FDEC 9 / DDEC 18), `files` (include resolution, bundled `Include` last),
  `glsl_compat` (legacy GLSL → 3.30 core: preludes, texture wrappers, declaration de-duplication, `#extension` hoisting, a
  pass-through vertex shader when a fragment has no `#vertex`; modes modernise / patch / off; `force_version` for the
  version test), `camera` (FragM's 2D / 3D maths), `presets`, `annotations`, `templates`, `examples` (the bundled
  `library/Include` + `library/Examples`), `document_format` (`.fafrag` JSON block, `.fragparams`, the `frAg` image key),
  `library_format`, `spline` (Catmull-Rom, FragM's fudge), `easing` (twelve-field curves through `QEasingCurve`),
  `animation` (clock, `frame_values`), `interpolate` (the *All parameters* mode), `render_settings` + `batch` (the CLI's
  work), `textures` (decoding, `#TexParameter`), `gradient_glsl` (gradients → GLSL), `mesh` (DE → voxels → surface nets →
  files), `preferences`.
* **GL** (`fragments/gl/`): `engine` (context, program cache, `FragBuildError` with mapped diagnostics, `TextureCache`),
  `surfaces` (ping-pong accumulation with depth), `passes`, `uniforms` (typed upload, tile projection), `job` (the
  render-service job; watchdog tiling: a subframe over `FRAG_SUBFRAME_BUDGET_MS` splits the next ones 2×2 … 4×4 with
  scissors), `tasks` (engine chores — *Test GLSL versions*, *Clear texture cache* — as priority jobs), `final` + `final_job`
  (tiles with padding, EXR with depth, every host format, ffmpeg), `mesh` (the DE probe: the fragment's shader with a
  generated `main`, k slices per draw), `diagnostics` (Mesa / NVIDIA / AMD log parsing).
* **UI** (`ui/fragments/`): window (coordination, F-keys, fullscreen, session, preferences apply / store), document (undo
  history, builds, locks, presets, cameras, animation), render_driver (generation-keyed submits, interactive scale,
  subframes-per-pass adaptation), viewport (cameras, depth probe, path overlay), parameter panel + widgets, code editor
  (highlighter, completer with GLSL docs and own-function signatures), log panel (clickable locations, log-to-file),
  tabs, actions, file actions (autoload, recent), library panel (thumbnails), animation controls / easing dialog /
  timeline window, render window + panels / batch dialog, gradient dialog, mesh export dialog + jobs, preferences
  dialog, help (the guide rendered from `docs/fragments.md`, the CLI page, the welcome note, links).
* **Host changes**: `render/service.py` (`EngineFactory` protocol, `payload`, `job_error`), `render/settings.py`
  (`RenderStats.facts`), `render/output.py` (`parameters_key`, `read_embedded_parameters`), `formats/ggr.py` (GIMP
  gradients with GIMP's exact blend maths; registered everywhere), `widgets/base_code_editor.set_font_size`, icons /
  glyphs, `library/catalog.FRAGMENT_CATALOG`, `config.FRAG_*`, main window `actionFragments` (F12) + `show_fragments`,
  `main.py --fragment`, `tools/render_frag.py`, `tests/conftest.NOT_SAMPLES` (+ `fragmentarium`).
* **Tests**: `test_fragments_preprocessor / compat / engine (incl. the slow corpus: 178 of 186 compile; the 8 failures are
  FragM's too) / window / files / animation / render / gradient / mesh / textures`, `tests/fragments_inventory.json`.
* Not ported (documented): Shader Asm, the EXR tools menu, `.fqs` scripts (→ the Python CLI), editor themes, spline
  occlusion by depth; the shared-context GL blit stays a possible later addition (read-back is not the bottleneck).
* Follow-up: `fragments/const_fold.py` (const initializers that call redefined functions — Math.frag's `sqrt` — are
  evaluated at build time; the lyapunov example now compiles, KNOWN_FAILURES = 7), *Build failed — see the log* label
  state (`FragDocument.build_failed_last`), clearer *Could not find* warning, GPU duty-cycle limiter
  (`FragRenderSettings.gpu_load`, preference *GPU load limit*) and *pause when hidden*, `Include/Primitives.frag` (~60
  SDF primitives, operators, folds; includes QuilezLib.frag), `Examples/Primitives/` (8) and `Examples/Distance
  Estimator Compendium/` (12, parameterised, attributed), the *Primitives playground* template, *Insert command ▸
  Primitives / Operators and folds*; inventory snapshot 206 examples.
* Round 10b (user requests): `Examples/Fractalchemy Collection/` (12 fragments) + `Include/Triplex.frag`; colour grading
  (`fragments/grading.py`, `gl/grading.py`, `grading_panel.py`; metadata `grading`); debug views (`gl/debug.py` depth display,
  `de_slice_dialog.py` on `DistanceProbe.sample_plane`); DE composer (`fragments/composer.py`, `composer_dialog.py`;
  metadata `tabs.composer`); Shadertoy importer (`fragments/shadertoy.py`, `shadertoy_dialog.py`); camera bookmarks +
  flight recording (`camera_actions.py`; metadata `tabs.bookmarks`); manual render mode (`RenderDriver.manual`);
  performance HUD (`FragViewport.hud_lines`, `BuildFacts.subframe_ms`); colours from a gradient (`ParameterActions`);
  sparse-block meshing (`mesh.build_de_mesh_sparse`, up to 4096³). Fixes: the colour picker's window close now keeps the
  colour (`KeepingColorPicker`), thumbnails no longer evict the viewport's accumulation (`FragRenderSettings.drop_surface`;
  a redisplay on an empty surface renders normally), bundled files guarded on every write path (`_write` refuses the
  library, `document_folder`, "(example)" tab marker). Not done: the shared-context GL blit (read-back is not the
  bottleneck; a Qt/moderngl share is platform-fragile and cannot be verified offscreen). Inventory: 218 examples.
* Round 10c: Koch fractals (`2D - Koch Snowflake`, `3D - Koch Snowflake Prism`, `3D - Koch Tetrahedron` — the face-tetrahedra
  IFS with nearest-branch selection that converges to a cube); UI: parameter filter, row context menu (reset / randomize /
  copy / paste; `GuiParameter.random_value`), *Randomize group* F6, next / previous preset, viewport context menu
  (`viewport_menu_requested` on a right-click without drag), *Copy image*, *Reset camera*, tab context menu + middle-click
  close, `Ctrl+E` editor pane, editor font zoom (`GlslCodeEditor.zoom_requested`), status-bar accumulation progress, log
  warning de-duplication. Inventory: 221 examples.
* Round 10d (the 21 suggestions + 4 items): **layout** — `parameter_groups.py` (collapsible sections / FragM tabs, the ⊞
  button, preference `parameter_layout`), the Grading page inside the Parameters dock; **navigation** — orbit style
  (`Camera3D.orbit / pan_screen / dolly_target / view_from / turned_about_target`, `FragViewport.navigation`, numpad views,
  turntable, the Navigation toolbar, Camera ▸ Navigation style / View from, preference `navigation`); **reports** —
  `fragments/report.py` on the host's `render/report` package (`FragFinalSettings.report / report_format`, tile timings);
  **fractals** — Apollonian gasket, Indra's Pearls, Kleinian limit set, Dragon curves, Dragon ribbon, `Examples/Fractalchemy
  Tutorials/` 01–04 (`// STEP n:` comments); **editor** — `editor_tools.py` (`DiagnosticMarks` wavy underlines + hover,
  `SnippetSession` tab-stops, `MultiSelection` Ctrl+Shift+D / L), `fragments/definitions.py` (go to definition, Ctrl+click,
  into the includes via `goto_include_definition`), hover signatures, `CODE_SNIPPETS`, Esc kept from the fullscreen shortcut
  while a snippet / multi-selection / popup is active; `diff_dialog.py` + `file_actions.origin_path` (metadata `tabs.origin`);
  `walkthrough_panel.py` (steps + outline dock); **parameters** — favourites (`FAVOURITES_GROUP`, metadata `tabs.favourites`,
  row menu pin / unpin), `NudgeSlider` / `ExpSpinBox.stepBy` (Shift ×10, Ctrl ×0.1), `GuiParameter.mutated_value` +
  `ParameterPanel.mutate`, `history_strip.py` + `explore.py` (History dock: snapshots, auto, mutate, randomize),
  `preset_gallery.py`; **viewport** — `viewport_overlays.py` (`MiniMap`, `CompareWipe`, `RegionSelect`, `KeyframeHandles`),
  `region_selected` / `keyframe_moved` signals, `CameraActions.move_keyframe`; **rendering** — `fragments/stereo.py`
  (stereo eye shift, anaglyph / side-by-side compositing, region and tile matrices), `FragFinalSettings.region / stereo /
  eye_separation / panorama / tile_range / tile_dir / resume`, `FragFinalRenderer._render_eye` + tile `.npz` files,
  `FrameImage.missing_tiles`, the View panel, `TilesPanel.set_region`, `render_queue.py` (`RenderQueueWindow`,
  `FragRenderWindow.make_input`), `render_actions.py` (the Render menu's commands moved out of the window), CLI `--region --stereo --eye-separation --panorama --tile-range --tile-dir --resume
  --assemble`; **post stack** — `Grading.bloom / bloom_threshold / bloom_radius / aberration / grain / lut / lut_strength`,
  `fragments/lut.py` (`.cube` 3D / 1D), `GradingStage` bright + blur passes, 3D LUT texture, `take_notes`; **animation** —
  `graph_editor.py` (`GraphCanvas` with draggable curve handles, keyframe tracks) as the timeline's Graph tab,
  `TimelineWindow.curve_changed`; **mesh** — `DEMeshSettings.normals = gradient` (`gradient_normals`), `DEExportSettings.texture
  / uv_mode / texture_size / blender_script` (`bake_texture`, `fragments/blender_script.py`); **export DE** —
  `fragments/export_de.py` (closure of `DE` + `init`, baked constants, GLSL / Shadertoy / Unity / Unreal with a mechanical
  HLSL translation and notes), `export_de_dialog.py`; **library** — `fragments/library_meta.py` (tags, ratings, favourites
  in `<cache>/fragments/library_meta.json`, a regex index, search words, captions), `library_extras.py` (context menu,
  Show filter, thumbnail sizes, indexing on `root_scanned`), host `LibraryModel.set_search_text / set_caption`
  (`CAPTION_ROLE`), `FragThumbnailProvider.set_size`; **sessions** — `fragments/session.py` (`Session`, `SessionTab`,
  `AutosaveStore`), `session_actions.py` (save / open / autosave every `autosave_minutes` / *Recover last session*,
  announced in the log, never a start-up dialog), `FragDocument.mark_modified`. Shortcuts moved: record path
  `Ctrl+Shift+P`, queue `Ctrl+Shift+Q`, mutate `Shift+F6`, snapshot `Ctrl+F6`. Tests: `test_fragments_extras.py`
  (Qt-free) and `test_fragments_ui_extras.py` (Qt); the window test's drag assertion follows the orbit default.
  **controllers** — `fragments/controllers.py` (joystick `struct js_event` and raw MIDI parsers, `ControlMapping` /
  `Binding` / `apply_control`), `controller_input.py` (`DeviceReader` thread on Linux device files, `ControllerCoordinator`
  with learn mode and a 30 Hz apply tick, `ControllerDialog`; metadata `tabs.controllers`). Inventory: 230 examples (223
  compile). Not done: the shared-context GL blit (as before); controllers are Linux device files only (no MIDI / HID
  library in the environment — `DeviceReader` is the place to add a `mido` / `hid` backend).
* Round 10e: `Examples/Fractalchemy Collection/3D - Indra's Pearls.frag` (inversion group of a chain of kissing spheres —
  necklace ± poles, tetrahedron, octahedron, cube; exact DE: every pearl is a sphere mapped back through the recorded
  chain of inversions (`invertSphere`), pearls above `PearlSize` are invisible walls crossed in one small step, a cut
  plane, depth colouring; presets Default / Big pearls / Towards the limit set / Tetrahedron / Octahedron / Cube / Cut
  open / Schottky dust) and `3D - Kleinian Limit Set.frag` (the Maskit-slice construction in 3D with depth colouring;
  presets Default / Gasket / Down the tunnel / Open tower; `MaxRaySteps = 300` in the presets — the Jos Leys estimate
  needs many steps). Inventory: 232 examples (225 compile).
* Round 10f (user requests): the library pane's search box has a row to itself (the Show filter, thumbnail size and view
  buttons moved to a row below — `FragmentLibraryExtras._arrange_rows`); the host `FindBar` is a two-row grid (find row,
  replace row shown for Ctrl+H, wide text boxes) — every editor benefits; the Fragments output panel's report option is
  worded like the main renderer's ("Save fragment and render details beside the image"); render blockers are visible:
  `ProblemBanner` above the options with a *Fix* button (`FragFinalSettings.suggested_tiles / retiled` re-splits the same
  image into tiles under the 4096 limit), a status bar in the render window, red frames on the tile boxes
  (`TilesPanel.mark_problem`), a status-bar message in the Fragments window when the render window opens blocked; the
  tile-size message now says what to do. `JobWindowBase._build_layout(options_width=…)` and initial splitter sizes (the
  Fragments render window asks for 660 px so its rows are not clipped). Test hygiene: `tests/conftest.py` clears the
  phantom keyboard modifiers synthetic `sendEvent` key presses leave behind (the cause of the flaky flame-editor tests
  after the Fragments suites). Plan: Appendix E lists what is still open.
* Round 10g (plan leftovers): *Replace* is `Ctrl+Shift+F` (the standard key is `Ctrl+R` on some desktops — taken by
  *Render*; `Ctrl+H` in the editor still works, `BaseCodeEditor` accepts both); editor themes (`fragments/editor_themes.py`,
  `GlslHighlighter.set_colors`, `GlslCodeEditor.set_theme`, `BaseCodeEditor.gutter_colors / current_line_color`,
  `TabManager.theme`, *Edit ▸ Editor theme*, preference `editor_theme`); spline occlusion (`FragRenderSettings.read_depth`,
  `BuildFacts.depth`, `RenderDriver.want_depth / depth_buffer`, `camera.depth_to_distance` — also fixes the 3D pick for
  fragments without *DepthToAlpha*, whose depth is FragM's `1 − 1e-5/dist` encoding —, `FragViewport.set_occlusion /
  _hidden`, preference `occlude_paths`, *Animation ▸ Hide paths behind the surface*); EXR channel selection
  (`solid/hdri.read_exr_planes / exr_channel_names`, `textures.exr_rgba / exr_channels_of`, the sampler widget's channel
  boxes filled from the file and emitting `channels_edited`); the fp64 badge (`FragmentInfo.needs_fp64` with include
  recursion, version-guard and comment stripping; `LibraryModel.BADGE_ROLE` / `set_caption(badge=…)`; *Show ▸ Needs
  double precision*). The shared-context blit stays out on purpose (plan Appendix E says why).
* Fix: the Navigation toolbar's view actions (Front / Back / … ) raised `KeyError: False` — `QAction.triggered(bool)` was
  landing in the lambda's defaulted `side` parameter (`act()` connects `triggered`, unlike `QMenu.addAction(text, fn)`,
  which calls with no arguments); the lambda now takes `_checked` first. Covered by `test_view_actions_trigger_from_the_toolbar`.

## Round 11: Mutate & Breed, program-wide themes, readable editors, the Inspector, gradient-editor gestures
Plan: `plans/mutate-breed-themes-plan.md` (findings F1–F10, the decisions Q1–Q6, the phases and the progress log). One commit
per phase on top of `31cb317 baseline`.

* **Housekeeping / removals (Phase 1).** `ui/editor_preview.py` (dead, failed to import) and `render/report.py` (dead,
  shadowed by the `render/report/` package) deleted; `widgets/windows.bring_to_front` replaces the eight hand-written copies
  (and the main window's two show / raise / activate sequences). The stale *Detail* line left `docs/rendering.md` (no code
  remained). **`pitch_y` stays (decision Q2)**: it is still rendered (preview, final, solid renderers, Blender export), editable
  in the 3D Editor's *Camera ▸ Tilt* row and through the scripting API, written to `.flame` / `.fa`; the report is in the plan.
* **Inspector (Phase 2).** `ui/settings_panel.py: SettingsPanel` → `ui/inspector_panel.py: InspectorPanel`, widget
  `inspectorPanel`, *View ▸ Show/Hide Inspector* (`actionToggleInspector`), splitter tooltip; the tab key is `inspector/tab`
  with the old `panel/tab` read as a fallback.
* **The Gradient Library follows the fractal (Phase 3).** `GradientLink.follow_flame` on `flame_restored` (undo / redo / paste /
  script / `replace_flame_parameters`), with `_palette_seen` change detection so camera-only undos leave the editor alone;
  `GradientDocument.follow` keeps the entry link when the library showed the fractal's own entry, else a loose copy. **Switching
  fractals no longer prompts (decision Q1)**; the library still asks for its own Open / library clicks / strip and on quit.
* **Gradient editor gestures (Phase 4).** `model/node_ops.inserted_at / nudged_position`; `widgets/node_commands.NodeCommands`
  (the node operations, their `QAction`s and the colour picker, shared by the panel, the keys and the menus); `NodeBar`
  double-click, Delete / Backspace, ← / → (Shift ×10, `config.NODE_NUDGE_COARSE`), Enter, `menu_at`; `GradientStrip`
  double-click, focus proxy, *Add node here*.
* **Themes (Phase 5).** `themes/` (Qt-free): `model` (`Seed` → `derive` → `Theme`, `ROLES`, `CONTRAST_RULES` enforced with
  `ensure_contrast`), `catalog` (System + 38: Nord and six variations, 23 more dark, 8 more light), `nord`.
  `widgets/theming.py` (`ThemeManager`: Fusion + palette, System restore, `colorSchemeChanged`, persistence
  `appearance/theme`; `theme_color`, `on_theme_changed` — lazy for hidden widgets —, `set_themed_style`, `colored_html`),
  `widgets/theme_menu.py` (*View ▸ Theme*, `add_theme_groups`), `widgets/syntax.ThemedHighlighter` (the three highlighters),
  `BaseCodeEditor.apply_theme / pin_theme` (one implementation for the Script, Formula and Fragments editors),
  `icons.PaintedIconEngine` + `set_glyph_inks` (every painted icon repaints in the theme's ink). `fragments/editor_themes.py`
  is an adapter (Follow application theme by default; old preference values map). **Readability fixes**: `ValueTable` applies
  a row's text colour to every column (the Transform Editor's unreadable weights on dark desktops); origin tints, syntax,
  completion popup, drawer CSS, log / diff / diagnostics colours, hints, banners, error spans and canvases come from theme roles.
* **Mutate & Breed (Phases 6–7).** `fractal/blend.py` (moved out of `animation/interpolate.py`, re-exported there),
  `random_flame.attractor_bounds` / public `random_xform`, `fractal/mutation.py` (eleven operators in `OPERATORS`,
  `MutationOptions`, `mutants`, `settle`, `is_stable`), `fractal/breeding.py` (alternate / interpolate / union / mixed,
  gradient and camera sources, `children`). UI: `widgets/flame_grid.FlameGrid`, `ui/grid_renderer.GridRenderer`,
  `ui/mutation_panels` (`MutatePanel`, `BreedPanel`, `ParentSlot`), `ui/mutation_window.MutationWindow`; main window
  `actionMutate` (`Ctrl+M`, toolbar glyph `mutate`), lazy `mutation_window`, `config.MUTATION_*`. Adopting a cell is one
  `replace_flame_parameters` step (file link and name kept; decision Q4); the gradient editor follows without asking.
* **Tests.** `test_themes.py` (catalogue, Nord, every theme's contrast rules), `test_theming.py` (palette / style / persistence /
  menu / live editors / the ValueTable regression / icons / lazy recolouring), `test_mutation.py`, `test_mutation_window.py`
  (incl. *adopting a new gradient never prompts*), `test_gradient_link.py` (follow, no prompts), `test_node_editor.py`
  (gestures), `test_info_panel.py` (legacy tab key), `test_widgets.py` (`bring_to_front`); menu / toolbar lists updated.
  `test_status_bar_widgets_never_overlap` now waits for the layout instead of sleeping 50 ms (it was flaky).
* `tools/theme_snapshots.py`: screenshots of the windows in chosen themes, for reviewing readability.

### Review (architecture 40 / DRY 30 / comments 20 / tests 10)
| # | Critic | Finding | Correction |
|---|---|---|---|
| R1 | Architect | theme changes made every *hidden* window repopulate its 850-row lists (a test run slowed to a crawl with many windows alive) | `on_theme_changed(lazy=True)`: hidden owners recolour once, when next shown (test) |
| R2 | Architect | `on_theme_changed` first disconnected by hand on `destroyed` (errors at teardown) | a `_ThemeListener` child object: Qt drops the connection with its owner |
| R3 | Architect | assigning a highlighter forced a rehighlight inside subclass `__init__` (`CodeEditor._context_timer` missing) | the setter only sets the colours; a new highlighter highlights by itself |
| D1 | DRY | `breeding.children` repeated the mutants' retry loop | `mutation.settle(attempt, check, references, fallback)` for both |
| D2 | DRY | `GridRenderer.render` / `render_slot` built the settings twice; two theme-group menu builders | `render` calls `render_slot`; `theme_menu.add_theme_groups` |
| D3 | DRY | eight `bring_to_front` copies; five `#c0392b` error spans; hand-rolled themed style sheets | `widgets.windows.bring_to_front`, `colored_html`, `set_themed_style` |
| C1 | Comments | the Inspector's accessors and `DiffView.apply_theme` undocumented | docstrings (AST scan of every new module: none missing) |
| T1 | Tester | the gradient operator's rotation branch was never reached by the tests (it passed a wrong keyword) | fixed (`Adjustments.rotation`), and `test_every_operator_runs_on_many_seeds_and_flames` drives every branch |

Self-assessed: architecture 37 / 40, DRY 28 / 30, comments 18 / 20, tests 9 / 10 = **92**.

### Verification (round 11)
```
python3 -m pyflakes fractalchemy tests main.py tools        # clean (the script templates' expected names aside)
python3 -m pytest -q --ignore=tests/test_variations.py        # 684 passed, 1 skipped (baseline 586 passed, 1 skipped) — 29 min
python3 -m pytest -q tests/test_mutation_window.py tests/test_mutation.py tests/test_fragments_window.py \
    tests/test_fragments_ui_extras.py tests/test_theming.py tests/test_themes.py tests/test_animation.py   # 126 passed (after the review refactors)
python3 -m pytest -q tests/test_variations.py                # 1707 passed
python3 tools/theme_snapshots.py OUT "Nord" "Catppuccin Latte"   # screenshots reviewed; also System on a dark desktop palette
```

## Round 12: completing the plan; explicit state machines
**Completing the plan** (`plans/mutate-breed-themes-plan.md` §12 lists the eight items): Space regenerates in the Mutate &
Breed grid (the tooltips promised it); the Fractal Library's *Breed with Current Fractal* (`LibraryContextMenu(extra_actions=…)`,
`build()`); the remaining painted widgets on theme roles; the "every gesture reaches the fractal" test; the mutation tunables in
`config.py`; `FileActions` on `FileActionsBase`; `ColorPickerDialog._configure_fields` removed.

**State machines.** Every module was searched for implicit lifecycles (state flags, nullable job references, state / mode
fields, generation counters, load tickets) and each hit read; `docs/state-machines.md` is the result — the explicit machines
(generated) and an inventory of everything else with the decision and its reason.
* New Qt-free package `fractalchemy/machines/`: `core.py` (`MachineSpec` — states as a `StrEnum`, declared
  `(state, event) → state` steps, meanings, self-validation; `Machine` — `can`, `fire`, `fire_if`, `allowed`, `on_change`,
  `history`, `describe`; illegal events refused with a warning in the application, raising `IllegalTransition` under
  `set_strict(True)`, which `tests/conftest.py` turns on) and `specs.py` (all six machines, `ALL`).
* Converted (owners derive their buttons / labels / public properties from the machine; public APIs unchanged):
  `JobWindowBase` (`JOB`: the four render windows — **fixed: Stop → Pause hung the render thread**; `RenderControl.pause` now
  ignores a cancelled job too; ffmpeg's phase is the `_can_pause_now` hook; the phase line shows *(stopping)* —
  `RenderProgressPanel.show_note`), `ScriptEditorWindow` (`SCRIPT_RUN` — **fixed: a second Run could start before the first
  result was processed**; *Running… / waiting for the viewport… / Stopping…* labels), `MutationWindow` (`OFFSPRING`, a permanent
  status label), `FragDocument` (`BUILD`: `needs_build` / `build_failed_last` derived), `Playback` (`PLAYBACK`), `RenderQueueWindow`
  (`RENDER_QUEUE`: *stopping* is a state; Stop is disabled while it lasts).
* `tools/state_machines.py` writes the generated half of the document (`--check` for the tests).
* Tests: `test_machines.py` (primitive, every spec complete and reachable, no dead ends, the document current, the render
  control regression), `test_render_window.py` (Stop → Pause cannot hang), `test_scripting.py` (the early-Run race; `finish()`
  now waits for the window's state instead of sleeping), `test_mutation_window.py` (states and label), queue and playback
  assertions; the whole suite runs strict.
* Noted, not changed: `tests/test_fractal_files.py` (excluded by `pytest.ini`) targets an older architecture;
  `FractalFileActions` still duplicates `FileActionsBase` (different `file_written` signal).


## Round 13: live script parameters, recording, and the sixteen improvements
Plans: `plans/live-parameters-and-recording-plan.md` (Plan A, D1–D9) and `plans/improvements-s1-s16-plan.md` (E1–E15;
E7 = viewport only; `.chaos` curves read and written). Both are implemented; their §12 / §20 logs list the details.

**Foundations.** `FractalDocument` announces every change once more, after its specific signal, as `edited(kind)`;
edits that change nothing record nothing; `modified` follows the saved position (undoing back to the loaded / saved
state clears the `*`); every step has a readable label (`ui/undo_labels.py`: "Gamma", "Triangle 3", "Script: …") that
names the Undo / Redo actions and fills the Inspector's new **History** tab (`history()`, `jump_to()`, `state_at()`);
a non-script edit ends a script's undo token (an intermediate `update()` can no longer swallow a user's edit);
`apply_script(interactive=True)` renders live ticks at interactive resolution; `rename()` / `restore_unsaved()`;
`about_to_replace`. `FractalFileActions` now builds on `FileActionsBase` (`entry_written`, `note_write`, the
lossy-save question restored, the quit prompt). Ctrl+wheel zoom is worked out on a copy (it used to change the camera
outside the document, so Undo restored the centre but not the zoom).

**Scripts.** `param()` (scripting/parameters.py; the API's effects and `LiveRefused` for restricted runs; `ScriptResult`
gains declarations / values / effects / refused / seed / variables) and the **Parameters** tab with live re-runs
(`ui/script_live.py`, the `LIVE_PARAMS` machine; `SCRIPT_RUN` gains *rerunning* / *superseded*); twelve templates declare
parameters (+ *Live kaleidoscope*). **Record** (`ui/script_recorder.py` on `scripting/diff.py`: values or changes,
verified by execution, raw-model fallbacks; undo-aware blocks); the **console**; **pinned templates** and the main
window's **Scripts ▾** menu; **Explore script** in Mutate & Breed (`scripting/explore.py`, `NEEDS_SCRIPT`); **Animate…**
a parameter; **Run on Many Fractals** (`scripting/batch.py`, a `JobWindowBase`). API additions: `Transform.pre`,
`coloring.curve / set_curve`, `add_symmetry`, `list_gradient_presets` / `gradient.preset`, `gradient.adjust_stops /
rotate_stops`. Flame → Script now writes pre affines and curves (codegen.py shared with the diff).

**Main window.** Open Recent, crash recovery + the unsaved-edits shelf (`autosave.py`, `ui/recovery.py`, QLockFile per
instance; the Fragments autosave shares the file helpers), quit prompt, Copy Parameters As, before / after (`\`,
*View ▸ Compare with Original*), the command palette (`Ctrl+K` in every window: `search.py`, `widgets/command_palette.py`,
`ui/commands.py`; one shared application event filter serves every main window — a filter per window made the
test suite crawl), instant re-colouring (`RenderService.retone` / `submit(retain=True)`, jobs' `retone`), a quiet reload when
the shown file changes on disk (no dialog for a file caught mid-write; the library's open-file rescan is quiet too).

**Elsewhere.** Random Batch symmetry (`fractal/symmetry.py`); Transform Editor grips and parameter ranges
(`variations.constrain_param`, shared with the mutation engine — its seeded output is unchanged); `.chaos`: parameters
declared under another prefix (JuliaRandomN's `JRN_*`) are written, curves are read and written (`overall`, `0` / `5` /
`10` = R / G / B), default iterator names come back empty, new entries can be added (`ChaosFileFormat.append`); the dead
`fractal/formats/registry.py` is gone; `tests/test_fractal_files.py` is ported and runs again.

Tests added: test_document_history, test_recovery, test_format_roundtrip, test_script_parameters, test_script_live,
test_script_diff, test_script_recorder, test_script_batch_explore, test_script_tools, test_retone_compare,
test_editor_polish, test_command_palette (+ the ported test_fractal_files). `tests/conftest.py` gives every test its own
recovery folder and answers the unsaved-fractal quit question (`@pytest.mark.quit_prompt` for the real one).

## Round 14: the Compositor
Plan: `/home/stan/.opencode/plan/compositor-plan.md` (approved; phases 1a–1c, 2 and 3 implemented).

**The window.** A new Qt-free core (`fractalchemy/compositor/`: images, nodes, graph, evaluate, document, io) and a Qt
window (`fractalchemy/ui/compositor/`: window, painted canvas, node cells, facts panel, save dialog). One Input node
(a path + *Browse…*), any grading nodes, one non-deletable Output node; pan / zoom / drag / wire / rewire, Add ▾,
duplicate / delete, Del, cycle refusal; slider sweeps and node drags are one undo step each; graphs persist per source
path in `QSettings` (`compositor/graphs`); the image is always re-read from disk.

**The pipeline.** One image type — linear, straight-alpha `(H, W, 4)` float32 — converted only at the edges. Loading
linearises LDR files and reads EXR header facts (`fractalchemy:colorspace` / `fractalchemy:alpha` are the authority;
foreign EXRs are assumed linear Rec.709 / sRGB primaries with associated alpha, and unpremultiplied). Display goes
through the display-transform registry (initially sRGB); **amended by WP1 below**: OpenEXR saves are scene-linear
float (`save_linear_image`), while display-referred formats quantise to display uint16 and call the renderer's shared
`render/output.py` writer, so every format and its options behave the same; the grading recipe is embedded as plain
text. Evaluation is GUI-thread, debounced by `config.COMPOSITOR_EVAL_MS`, cached; *Refresh* re-reads and re-evaluates.

**Hand-off.** `JobWindowBase` gained `_extra_buttons()` / `_refresh_extra_controls()`. **Compositor** buttons are in the
Render Image, Render Animation, 3D render and Render Fragment windows, enabled only when a finished render left an
existing file on disk (the animation button uses the last existing frame; a deleted video's frames disable it) and
cleared when the loaded flame / scene / fragment changes. The main window owns the compositor, adds `actionCompositor`
(*Windows* + toolbar, `Ctrl+Alt+1`) and hides the window on quit.

**Tests.** `tests/test_compositor.py` (21): loading (8 / 16-bit PNG, JPEG, our and foreign EXR, associated-alpha
unpremultiply), the five processors, graph validation / cycle refusal / serialisation, evaluation and sRGB conversion,
recipe text, gesture undo / redo / listeners, per-path persistence. `tests/test_compositor_window.py` (19): the source
and composite in the window, a drag as one undo step, add / duplicate / delete, rewiring and a refused cycle, pan /
zoom, a slider sweep as one undo step, per-source graph restore, saving PNG / TIFF / EXR with the recipe, theme recolouring, missing source, the render
window's button enable / clear / EXR facts, the three phase-2 windows, the toolbar / menu action and the quit / restore
cycle. `tests/test_render_window.py` and `tests/test_main_window.py` updated for the new toolbar / menu entry.

Docs: README *Compositor window* + layout entries; `docs/compositor.md`.

### Verification (round 14)
```
QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_compositor.py tests/test_compositor_window.py \
    tests/test_main_window.py tests/test_render_window.py tests/test_image_panel.py tests/test_gradient_gestures.py
# 101 passed
QT_QPA_PLATFORM=offscreen python3 -m pytest -q --ignore=tests/test_variations.py    # module by module
# every module green except tests/test_fragments_engine.py's two environment-bound checks
python3 -m pyflakes fractalchemy tests main.py tools    # clean (the script templates' expected names aside)
```
The whole suite was run one module at a time (the single-process run exceeded 30 minutes on this machine).
`tests/test_fragments_engine.py` still fails two checks that are not compositor-related: the local GLSL driver offers
330 while two Experimental examples need 400 / 410, and the parameter inventory differs from the checked-in snapshot
(`tools/fragments_snapshot.py` was not regenerated). `tests/test_gradient_gestures.py` had drifted from the current
`menu_at` API and a missing `to_units`; that pre-existing mismatch was repaired so the suite can run.

## Round 15: starting from scratch

**Blank start.** `fractalchemy/fractal/defaults.py: blank_flame()` builds the canonical new document: one linear transform
on the reference triangle, the default 800 × 600 camera (`scale = width / 4`, the Apophysis framing) and the
*Yellow · cyan · magenta* preset gradient, named `untitled`.

**Main window.** `File ▸ New Fractal` (`Ctrl+N`, toolbar New) calls `MainWindow.new_fractal()`: `show_flame(blank_flame())`
then `show_editor()`. The new flame has no source path, so the title reads *Fractalchemy — untitled* until Save falls
through to *Save As ▸ New File*; replacing a modified fractal shelves its edits exactly like opening another file.

**Transform Editor.** `New flame` and `Add transform` are no longer `flame_dependent`: with no document,
`TransformOperations.new_flame()` / `add()` start `blank_flame()` instead of returning / doing nothing. The editor then
follows the usual `flame_replaced` path (selection 0, rebuilt triangles, fit).

Tests: `test_main_window.py` (the menu / toolbar entries, the untitled default, Save As routing, the unsaved shelf) and
`test_editor.py` (New flame and Add transform from an empty document); the exact toolbar list in `test_image_panel.py`
was updated. README documents the action and the editor's empty-document behaviour.

### Verification (round 15)
```
QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_main_window.py tests/test_editor.py \
    tests/test_image_panel.py tests/test_recovery.py
# 83 passed (22 + 31 + 17 + 13)
python3 -m pyflakes fractalchemy tests main.py tools    # clean apart from the script templates' expected names
```

## Compositor WP1 — linear save/display boundary

Branch `compositor`, tasks WP1-1 through WP1-6 from `plans/compositor-tasks.md` (pinned contract in
`plans/compositor-tests.md`). The compositor pipeline remains linear straight-alpha float32; the save and display edges
now respect that boundary instead of assuming display-referred uint16 everywhere.

* **WP1-1 / WP1-2 (colour single owner + registry)** — `fractalchemy/compositor/colour.py` owns the sRGB EOTF/OETF,
  colour-parameter decoding and the display-transform registry (`register_display_transform` /
  `unregister_display_transform`, default `"srgb"` labelled *Standard sRGB*; unknown ids fall back silently).
  `io.py` owns `DISPLAY_TRANSFORM_KEY = "compositor/display_transform"` with `load_display_transform` /
  `save_display_transform`; `tests/conftest.py` adds the `test_transform` fixture (`"test-invert"`).
* **WP1-3 (additive linear writer)** — `fractalchemy/render/output.py::save_linear_image` writes a scene-linear float
  RGBA array to OpenEXR (32-bit float unless `SaveOptions.depth == 16` → half, associated/premultiplied alpha when
  transparent, HDR values > 1 and float precision preserved, scene-linear colourspace attribute); `SaveOptions`
  gained `graph_json`. The renderer's existing display-referred `save_image` path is unchanged.
* **WP1-4 (format-aware saves + dialog)** — `save_composite()` takes a defaulted `display_transform="srgb"` sixth
  argument: EXR dispatches to `save_linear_image` (no uint16 quantisation), LDR formats go through
  `to_display_uint16(composite, display_transform)` then `save_image`. `CompositorSaveDialog` defaults a new EXR save
  to 32-bit float depth while preserving an explicit 16-bit half choice across format switches; the renderer's
  `OutputPanel` default stays 16-bit. Facts panel wording now states scene-linear OpenEXR vs display-referred LDR
  honestly (the stale display-referred-16-bit save wording is removed).
* **WP1-5 (persist and wire the transform)** — `CompositorWindow` loads the transform from QSettings on construction
  (missing/malformed/unknown → silent sRGB), converts viewer previews (`to_display_rgba8`) and LDR saves through the
  selected transform, re-converts cached raw composites on change without re-evaluating the graph, and persists on
  `save_state()` under `compositor/display_transform`. No UI selector yet (that is WP7-1).
* **WP1-6 (docs)** — `docs/compositor.md` Saving/Persistence/data-edge sections and the README *Compositor window*
  section document the scene-linear EXR path, the 32-bit default / explicit 16-bit half choice, the display-transform
  registry (initial *Standard sRGB*), the recipe, the `save_linear_image` entry point, the
  `compositor/display_transform` key and unchanged renderer output. `tests/test_compositor_docs.py` checks the docs
  and this log (case-insensitive tokens, with no claim that OpenEXR is display-referred).

Test/fixture updates: `tests/test_compositor_colour.py` (new), `tests/test_compositor_window.py` (WP1-4/WP1-5 pinned
tests; 5-arg `save_composite` stubs updated deliberately), `tests/test_final_render.py` (`save_linear_image` writer
tests), `tests/test_compositor.py` (colour import moved to `colour.py`), `tests/conftest.py` (`test_transform`).

### Verification (WP1)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_colour.py \
    tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_final_render.py
# 201 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_main_window.py tests/test_fragments_files.py \
    tests/test_animation.py
# 47 passed
.venv/bin/ruff check .    # All checks passed!
.venv/bin/pytest -q tests/test_compositor_docs.py    # 2 passed
```

## Compositor WP2 — premultiplied-alpha contract (complete)

Branch `compositor`, tasks from `plans/compositor-tasks.md` against the pinned contract in
`plans/compositor-tests.md`. The pipeline stays linear straight-alpha float32; spatial operations now premultiply
before filtering/resampling and safely unpremultiply once at the end, so hidden RGB under alpha 0 cannot bleed into
visible pixels. Completed tasks (WP2-4 shipped before WP2-3 per the dependency line):

* **WP2-1 (`86c3fe9`) — shared alpha helpers** — new `fractalchemy/compositor/alpha.py` with
  `ALPHA_EPSILON = 1e-8`, `safe_alpha`, `premultiply`, `unpremultiply`, `run_premultiplied` and `run_gaussian`
  (`include_alpha=False` passes alpha through bit-for-bit); exported from `compositor/__init__.py`, listed in
  `docs/compositor.md`, and covered by the new `tests/test_compositor_alpha.py`.
* **WP2-2 (`08c3b50`) — Gaussian blur family on the shared contract** — `_blur_image` delegates to `run_gaussian`;
  `_blur_plane` keeps 2-D mask blurring; `_bright_pass` returns straight alpha; `_zero_unsafe_rgb` clears RGB where
  `safe_alpha` is false; `glow`/`fog_glow`, `streaks`, `high_pass`, `low_pass`, `sharpen` and `diffusion` clean or
  run their base/halo premultiplied, removing dark fringes and hidden-RGB bleed.
* **WP2-4 (`6313182`) — resampling and geometry alpha-safe** — added `sample_plane`, `sample_premultiplied`,
  `shift_plane`, `shift_premultiplied` in `alpha.py`; `_sample`/`_shift` dispatch 2-D planes to the plane helpers and
  RGBA images to premultiplied helpers; `border_extend` extends premultiplied colour safely; lossless flips, quarter
  turns, tile replication and the wrap mode of `offset_wrap` remain bit-exact per-channel permutations. Documented
  the data-model resampling contract in `docs/compositor.md`. Known follow-up candidate: default `corner_pin` has
  SVD homography noise on the order of 1e-16, so it is excluded from exact identity tests (not a WP2-4 regression).
* **WP2-3 (`dfa69ce`) — spatial filters and premultiplied RGBA morphology** — `box_blur`, `median`, `bilateral`,
  `defocus`, `denoise`, `pixelate`, `zoom_blur` and `radial_blur` filter/resample and average-shift in premultiplied
  RGBA and unpremultiply once; `motion_blur`/`directional_blur` consume the existing premultiplied `_average_shifts`.
  **Intentional appearance correction:** `erode`, `dilate`, `open` and `close` filter **all four premultiplied RGBA
  channels** (not alpha alone), then unpremultiply safely, so edge colour is clipped with coverage; zero
  radius/size/strength/amount remain exact no-ops. Documented in `docs/compositor.md`.
* **WP2-5 (`8131f54`) — W3C-style premultiplied blend and compositing** — `_blend_rgb` keeps the pinned 15-mode
  straight-colour `B(Cb, Cs)` table and guarded Divide / Colour Dodge / Colour Burn denominators (float32 inputs,
  or float64 when given float64 for guard precision); new `_composite_images` implements
  `co = as*(1-ab)*Cs + as*ab*B(Cb, Cs) + (1-as)*ab*Cb` and `ao_raw = as + ab*(1-as)` with
  `as = fg.a * factor * clip(mask, 0, 1)` (mask only when supplied), no input colour/alpha/factor pre-clamp,
  straight output via shared `alpha.unpremultiply` and `alpha.safe_alpha` on raw float64 `ao_raw` (RGB exactly 0
  when unsafe, output alpha clipped only here). `_over`, `_mix_images`, `_mix`/merge, `_alpha_over`, `_alpha_under`
  (existing background-as-source call order preserved), `_key_mix`, `_texture_overlay` and `_drop_shadow` route
  through it; `_premultiply` / `_unpremultiply` nodes call the shared WP2-1 helpers directly. `dissolve` interpolates
  premultiplied RGBA then safely unpremultiplies; `difference`, `light_wrap`, `stroke` and `z_combine` zero RGB
  where alpha is unsafe; `stroke` decodes its colour with `colour.decode_colour_param` (linear) and composites the
  ring over the image via `_over`; `light_wrap` adds the shared premultiplied blurred background weighted by inverse
  foreground alpha (`(1 - fg.a) * (1 - mask) * intensity`). `premultiplied_merge` is the pinned explicit pointwise
  premultiply operation (`fg` RGB × alpha, alpha shared-bit-identical; legacy `input`/`bg` fallback, declared
  `bg`/`factor` kept for graph compatibility, no double premultiply). Mask/key paths (`luma_key`, `chroma_key`,
  `despill`/`spill_suppress`, `edge_extend`, `holdout`, `mask_mix`) zero unsafe RGB while masks remain 2-D float32;
  `_porter_duff` deliberately untouched (WP2-6). **Intentional appearance correction:** semi-transparent blends and
  composites now follow associated-alpha source-over maths; opaque outputs are numerically unchanged. Documented in
  `docs/compositor.md`.
* **WP2-6 (`88e3022`) — explicit straight-alpha Porter-Duff modes** — `_porter_duff` implements exactly the six
  declared modes (`Over`, `In`, `Out`, `Atop`, `Xor`, `Under`) with the pinned straight-alpha reference equations.
  `Over` delegates to `_over(fg, bg)` and `Under` to `_over(bg, fg)` (shared WP2-5 composite helper); `In`, `Out`,
  `Atop` and `Xor` compute `co`/`ao` once in float64, return straight float32 RGBA via shared `alpha.unpremultiply`
  and `safe_alpha` (RGB exactly 0 when output alpha is unsafe), and clip only the final output alpha to 0..1.
  Unknown modes raise `ValueError` instead of silently falling back; node spec, socket keys (`fg`, `bg`, image
  type), output key (`output`), mode enum and `Over` default are unchanged. Documented the six-mode contract and
  intentional semi-transparent appearance correction in `docs/compositor.md`.
* **WP2-7 (`af97b3a`) — alpha classification and coverage guard** — `nodes.ALPHA_CLASSIFICATIONS` classifies every
  one of the 144 `NODE_KINDS` into the five pinned families (`raw` exactly the 10 data kinds, `spatial` 27,
  `composite` 15, `explicit` 18 geometry/resampling kinds, `pointwise` 74); `alpha_category(kind)` returns the
  family or raises `KeyError`, and `alpha_coverage_problems(kinds)` lists unclassified/unknown-category kinds
  (`[]` for all `NODE_KINDS`). All three (plus `ALPHA_CATEGORIES`) are exported from `nodes.__all__` and
  `fractalchemy.compositor`. Local `1e-8` literals in `nodes.py` now reference `ALPHA_EPSILON` (same value).
  Audit fixes zero unsafe RGB in `shape`, `set_alpha`, `alpha_from_luma`, `invert_alpha`, `copy_alpha`, `copy_rgb`,
  `alpha_threshold`, `channel_boolean`, `set_channel`, `shuffle`, `combine_rgba`, `combine_hsva`, feathered
  `crop` and alpha-selected `invert`; masks/keying/edge paths keep 2-D float32 mattes. `docs/compositor.md`
  documents the families, coverage guard and audit fixes.
* **WP2-8 (`444d485`) — alpha contract documentation and appearance notes** — `docs/compositor.md` now has a clear
  “Image contract and alpha” section describing linear straight-alpha float32 `Value` images, the
  `compositor/alpha.py` helpers and `1e-8` epsilon, premultiplied filtering/resampling/compositing, the explicit
  Porter-Duff modes, the classification/coverage guard, and the affected node families (filters/morphology,
  resampling/geometry, compositing/blending, keying/mattes/masks). It states the intentional appearance change for
  hidden RGB and semi-transparent blends, that morphology filters RGBA colour (not alpha alone), and cross-references
  the WP4 colour-and-appearance notes. `tests/test_compositor_docs.py` adds the WP2 docs-contract test and the
  TASK_STATE/WP2 suite check.

Test/fixture updates: `tests/test_compositor_alpha.py` extended with the WP2-1..WP2-7 contract tests (60 after
WP2-4, 80 after WP2-3, 116 after WP2-5, 173 after WP2-6, 178 after WP2-7; WP2-6 adds the independent
`ref_porter_duff` reference and mode × alpha-pair table, and WP2-7 adds the classification/coverage, AST
duplicate-premultiply, fringe key/matte/stroke, 2-D mask and existing-broadness tests).
`tests/test_compositor_docs.py` adds the WP2 docs contract and TASK_STATE/suite tests (4 docs tests after WP2-8).
`plans/compositor-{tasks,tests,improvements-plan}.md` carry completion progress; contract text is unchanged.

### Verification (WP2 exit)
```
.venv/bin/pytest -q tests/test_compositor_alpha.py
# 178 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_alpha.py tests/test_compositor.py \
    tests/test_compositor_typed.py
# 236 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py
# 380 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
.venv/bin/pytest -q tests/test_compositor_docs.py    # 4 passed
```

WP2 exit criteria verified: fringe/key/matte/stroke and hidden-RGB tests pass; the independent blend and
Porter-Duff formula references match; opaque grading/compositing regressions are unchanged
(`tests/test_compositor.py` and the opaque alpha tests); the classification/coverage guard and the AST
duplicate-premultiply checks pass.

Next task: **WP3-1** — declare domain-policy metadata for every node kind.

## Compositor WP3 — real raster domains for dimension-changing nodes (complete)

Branch `compositor`, tasks from `plans/compositor-tasks.md` against the pinned contract in
`plans/compositor-tests.md`. Every value array owns its shape; `EvalContext.width/height` is only the
source/reference domain. Completed tasks:

* **WP3-1 (`16646ee`) — domain-policy metadata for every node kind** — `nodes.py` adds the frozen
  `DomainPolicy(policy, domain_input=None, fit_aux_inputs=False)` dataclass, `DOMAIN_POLICY_KINDS`,
  `DOMAIN_POLICIES` covering all 144 `NODE_KINDS`, `domain_policy(kind)` (raises `KeyError` for an unknown
  kind) and the `domain_coverage_problems` guard; all are exported from `nodes.__all__` and
  `fractalchemy.compositor`. Pinned families: generator 17 (sources, procedural generators, mask generators,
  `value`/`time` at the reference resolution — `read_image` intentionally included), explicit 6 (`crop`,
  `resize`, `reformat`, `rotate90`, `tile`, `border_extend`), data 1 (`viewer`), combine 38 (each naming an
  existing `domain_input` socket: `mix`/`alpha_over`/`alpha_under`/`porter_duff`/`key_mix`/`light_wrap`/
  `premultiplied_merge` → `bg`, `merge`/`dissolve`/`difference` → `b`, etc.; `fit_aux_inputs=True` for the 33
  pinned spatial combines, `False` for `math`/`scalar_mix`/`compare`/`switch`/`switch_data`), and inherit 82
  (everything else, pinned explicitly so a newly added kind is reported unclassified rather than silently
  inheriting). No processor behaviour, node spec, parameter default or serialisation changes.

Test/fixture updates: new `tests/test_compositor_domain.py` with the five pinned WP3-1 tests (dataclass
defaults + unknown-kind `KeyError`; coverage/validity over every kind incl. the synthetic-unclassified and
monkeypatched negative cases; exact pinned family / `domain_input` / `fit_aux_inputs` tables; the frozen
pre-WP3 serialisation of `CompositorGraph.default()` plus unchanged `crop`/`resize`/`mix` specs; and
representative processors — `exposure`, `crop`, `color`, `mix` — still running unchanged).

### Verification (WP3-1)
```
.venv/bin/pytest -q tests/test_compositor_domain.py    # 5 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 385 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

* **WP3-2 (`fdf76e1`) — domain-aware conversions and removal of implicit stretching** — the conversion
  API is pinned to `to_image(value, context, domain=None, *, fit=False)` / `to_mask` / `to_scalar` /
  `to_vector(value, context, channels=3, domain=None, *, fit=False)`: without `fit` an existing spatial
  value keeps its own shape (no implicit stretching to the source canvas), `fit=True` resamples it
  explicitly to `domain` (or the context), and constants (`None`/scalar/colour) broadcast to `domain` or
  the context. New helpers `_spatial_shape` and `_conversion_target`, plus
  `resolve_domain(policy, inputs, context, supplied=None)` implementing the pinned precedence (generator /
  data → context; explicit → `supplied`; combine → the declared `domain_input` socket's spatial shape,
  else context + a recorded diagnostic; inherit → the first spatial input's shape, then the declared
  socket, then context) — exported from `nodes.__all__` and `fractalchemy.compositor`. `EvalContext`
  gains the lightweight `diagnostics: list[str] | None` sink and `record_diagnostic()` (the structured
  `EvaluationDiagnostic` / `EvaluationError` and the strict evaluator arrive in WP3-7). `process_node`
  records a diagnostic when a required primary input is missing (naming the kind; the processor still
  runs and the absent socket converts to transparent zeros at the context domain), never coerces outputs
  back to context dims, and validates outputs — IMAGE must be non-empty `(H, W, 4)`, MASK non-empty 2-D,
  else `ValueError` naming kind/socket/shape. A family-level migration checklist comment groups every
  processor (source/generators, pointwise, spatial, explicit geometry, combine, mask/channel utilities,
  data-only) and names how each calls the new API; WP3-3–WP3-5 implement the families. Targeted
  call-site fixes (all marked as transitions): `color_ramp` fits its scalar input to the context
  explicitly (generator rule); `combine_rgb`/`combine_rgba`/`combine_hsva` fit their channel planes to
  the context exactly as before WP3; `copy_alpha`/`copy_rgb`/`set_alpha`/`despill`/`edge_extend`/
  `holdout`/`mask_mix` align their optional aux plane to the primary image's own domain (the kind's
  declared `domain_input`); `displace`/`stmap` align the vector field to the image's domain.
  `_fit_shape` accepts size-1 constants (numpy-2 `float()` guard) with its frozen bilinear-zoom +
  top-left crop/pad contract unchanged. `docs/compositor.md` documents the explicit raster-domain
  semantics.

Test/fixture updates: `tests/test_compositor_domain.py` gains the eight pinned WP3-2 tests (own-shape
pass-through + `fit=True` reference resample; colour/mask/scalar/vector broadcast to the supplied domain
without context fallback; `to_mask` alpha at the resolved domain; the full `resolve_domain` precedence
matrix incl. the missing-declared-socket diagnostic; missing primary → context-domain zeros + one
naming diagnostic; no output coercion incl. the crop `(4, 4, 4)` conversion boundary; bad-output
validation for `(3, 5, 3)` / `(0, 5, 4)` images and a 1-D mask; the legacy `_fit_shape`/`_resized`
scipy reference).

### Verification (WP3-2)
```
.venv/bin/pytest -q tests/test_compositor_domain.py    # 13 passed (5 WP3-1 + 8 WP3-2)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 393 passed, 6 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/    # 2994 passed, 6 skipped, 4 failed
# the 4 failures (test_fragments_engine snapshot/compile, test_variations GLSL waves4/waves42) are
# pre-existing on the branch — confirmed identical with the WP3-2 changes stashed
.venv/bin/ruff check .    # All checks passed!
```

* **WP3-3 (`2bb0ba6`) — migrate explicit geometry processors and validate their dimensions** —
  `nodes.py` adds `MAX_IMAGE_DIMENSION = 8192` (exported from `nodes.__all__` and
  `fractalchemy.compositor`), `_require_dimension` / `_require_output_shape` validation (positive
  integers ≤ 8192, messages naming `width` / `height` / `tile` / `border`) and `_resample_image`
  (endpoint-mapped coordinates through the shared premultiplied `sample_premultiplied` sampler; a
  same-size resample still clears hidden RGB under unsafe alpha). Explicit processors resolve their input
  at its own shape and validate before allocation: `crop` uses the pinned clamped half-to-even bounds
  (`(0.25,0.25,0.5,0.5)` on `(9,11)` → `(5,6,4)` etc.) guaranteeing ≥1 pixel and a cropped-shape
  smoothstep feather matte that preserves centre alpha, fades edges, and clears unsafe RGB; `resize`
  targets exact `(height, width, 4)` with `Nearest` / `Bilinear` / `Bicubic` orders 0/1/3; `reformat`
  implements Stretch, aspect-preserving centered Fit with transparent letterbox/pillarbox, and Fill with
  centered crop on an explicit canvas (intermediate scaled dimensions guarded too); `rotate90` swaps
  dimensions for 90°/270° as a lossless contiguous copy; `tile` rejects counts <1 instead of clamping,
  builds the 2×2 mirrored block before tiling when `mirror=True`, and guards output dimensions;
  `border_extend` rejects negative pads and over-limit output, using lossless straight `np.pad`
  (`edge` / `wrap` / transparent zeros), so hidden RGB under alpha 0 travels with its pixel while alpha
  stays 0. The shape-preserving geometry audit (`corner_pin`, `mirror`, `offset_wrap`, `shear`,
  `transform`, `polar`, `kaleidoscope`, `twirl`, `ripple`, `displace`, `stmap`, `lens_distortion`,
  `pixelate`) verifies input dims/dtype/no-fringe plus exact identity (transform snaps sub-epsilon edge
  overshoot so identity has no sliver). `docs/compositor.md` documents the WP3-3 dimension and geometry
  semantics; node parameter names/defaults/serialisation are unchanged.

Test/fixture updates: `tests/test_compositor_domain.py` gains the nine pinned WP3-3 test functions
(`test_crop_dimensions_odd_sizes_and_clamped_bounds`, parametrised
`test_resize_exact_dimensions_all_filters_and_alpha_safe`,
`test_reformat_stretch_fit_fill_canvas_and_letterbox`,
`test_rotate90_all_turns_swap_dimensions_losslessly`,
`test_tile_and_mirror_dims_and_exact_replication`, `test_border_extend_modes_and_dimensions`,
parametrised `test_preserve_dimension_geometry_contracts` plus identity assertions,
parametrised `test_explicit_geometry_rejects_invalid_dimensions_before_allocating`, and
`test_explicit_geometry_graph_pipeline_through_evaluate`). `tests/test_compositor_alpha.py` updates the
two border-extend expectations deliberately (pinned WP3-3 straight-pad contract): border integer padding
is lossless straight copy preserving hidden RGB under alpha 0, which must never become visible or leak
into foreground.

### Verification (WP3-3)
```
.venv/bin/pytest -q tests/test_compositor_domain.py    # 44 passed (5 WP3-1 + 8 WP3-2 + 31 WP3-3 cases)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 424 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

* **WP3-4 (`3535b65`) — generators and source/constant nodes use only the reference domain** — audit of every
generator / source / constant processor (`color`, `gradient`, `checker`, `grid`, `noise`, `voronoi`,
`wave`, `bricks`, `shape`, `read_image`, `constant_mask`, `noise_mask`, `time`, `rectangle_mask`, `ellipse_mask`,
`value`; plus `color_ramp` and the `_scalar_input` default) confirms they build from `context.height` /
`context.width` only and never read upstream shapes: image outputs are `(H, W, 4)` float32, mask / scalar / value /
time outputs (including `shape`'s `matte` and `noise` / `voronoi` / `wave`'s `value`) are `(H, W)` float32. The single
behaviour change is `_read_image`: it caches the raw source pixels by resolved path under `context.images` and
resamples each call into the current context through the shared alpha-safe `_resample_image` helper. Repeating the
same context hits the cache without rereading the file; a different context sharing the cache resamples the raw
source instead of returning a stale raster; premultiplied sampling keeps hidden RGB under transparent pixels from
bleeding into visible pixels. `color_ramp` continues to fit its scalar input to the context; `_scalar_input` keeps
its context-shaped default and preserves a supplied spatial shape until WP3-5 combine-domain fitting; the
`matte_from_depth` classification audit confirms it remains an `inherit` kind (follows the supplied depth field's
shape, context when absent). `docs/compositor.md` documents the WP3-4 reference-domain and Read Image cache
semantics; node parameter names, defaults and serialisation are unchanged.

Tests: `tests/test_compositor_domain.py` gains the six pinned WP3-4 test functions
(`test_every_generator_uses_context_dimensions`, `test_generators_ignore_resized_upstream_graph_domain`,
`test_generator_pattern_values_use_context_grid_not_resized`,
`test_read_image_resamples_to_context_domain_and_caches`, `test_masks_and_scalar_constants_context_shapes`,
`test_noise_determinism_unaffected_by_reference_resolution`). `tzero-mcp` `audit_code_quality` on `nodes.py`
reported T-001/T-002 PASS, T-003 verified, and only pre-existing T-004 style smells; its domain symbol search was
used during the audit.

### Verification (WP3-4)
```
.venv/bin/pytest -q tests/test_compositor_domain.py    # 50 passed (5 WP3-1 + 8 WP3-2 + 31 WP3-3 + 6 WP3-4 cases)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 430 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/pytest -q tests/test_compositor_docs.py       # 4 passed
.venv/bin/ruff check .                                   # All checks passed!
```

* **WP3-5 (`90bd000`) — combine policies and auxiliary-input resampling** — every combine/multi-input
processor now resolves its output raster from the declared `domain_input` socket through
`resolve_domain(domain_policy(kind), inputs, context)` and never from the context or an auxiliary input:
`mix` / `alpha_over` / `alpha_under` / `porter_duff` / `key_mix` / `light_wrap` / `premultiplied_merge`
use `bg`; `merge` / `dissolve` / `difference` use `b`; `mask_combine` uses `a`; `combine_rgba` /
`combine_rgb` / `combine_pass` use `r`; `combine_hsva` uses `h`; `z_combine` / `depth_merge` use `image_a`;
the key/matte/mask, channel and utility families (`copy_alpha`, `copy_rgb`, `set_alpha`, `displace`,
`stmap`, `defocus`, `channel_boolean`, `chroma_key`, `difference_key`, `despill`, `edge_extend`,
`holdout`, `mask_mix`, `stroke`, `drop_shadow`, `texture_overlay`, `math`, `scalar_mix`, `compare`) use
`input`. A missing domain socket falls back to the context domain with a recorded diagnostic. Fitting
combine kinds fit **all** spatial auxiliaries to the resolved domain through one shared path
(`to_image` / `to_mask` / `to_scalar` / `to_vector` with `fit=True`); `to_image(..., fit=True)` resamples
mismatched images through the shared **alpha-safe** `_resample_image`/premultiplied sampler (and image →
scalar luma also resamples alpha-safely), so hidden RGB under alpha 0 never bleeds into visible pixels,
while masks stay 2-D and same-size values remain exact. `math` / `scalar_mix` / `compare` keep
`fit_aux_inputs=False`: constants broadcast to the resolved domain, same-shape spatial fields pass
through, and mismatched spatial fields (including `scalar_mix.mask`) are ignored with a diagnostic
(default used) rather than resampled or used to resize the output. `switch` / `switch_data` clamp
`index` to `min(4, max(1, index))` and use only that selected socket's array shape/type; there is no
fallback to another wired branch, and a missing selection emits a transparent / zero default at the
context domain with a diagnostic. Legacy `mix`/`merge` socket aliases (`fg`/`bg` vs `a`/`b`) still work
with the declared background socket winning. `docs/compositor.md` documents the combine socket table,
auxiliary resampling, scalar-utility rejection and switch selection rules; specs/defaults/serialisation
are unchanged.

Tests: `tests/test_compositor_domain.py` gains the seven pinned WP3-5 test functions
(`test_every_combine_kind_outputs_declared_domain_shape`, `test_combine_socket_wins_for_key_families`,
`test_combine_aux_resample_value_and_hidden_rgb_safety`,
`test_combine_missing_domain_socket_falls_back_to_context_with_diagnostic`,
`test_switch_output_follows_selected_socket_shape`,
`test_mask_combine_and_channel_combine_align_masks_2d`,
`test_same_size_combine_values_unchanged_by_domain_refactor`). `tzero-mcp` `audit_code_quality` on
`nodes.py` reported T-001/T-002 PASS, T-003 verified, and only pre-existing T-004 style smells.

### Verification (WP3-5)
```
.venv/bin/pytest -q tests/test_compositor_domain.py    # 57 passed (50 prior + 7 WP3-5 functions)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 437 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

* **WP3-6 (`f0728d8`) — evaluator, viewers, facts and save honour actual output dimensions** —
`GraphEvaluator.viewer_image` no longer coerces a viewer's input through `to_image(value, context)`:
`evaluate.py` now has a shape-preserving `_viewer_rgba` conversion (with no `to_image` import or call
in the module) so explicit Crop / Resize / Reformat / Rotate90 / Tile / BorderExtend outputs keep their
actual `(H, W, 4)` rasters through `evaluate`, `evaluate_all` and `GraphEvaluator.viewer_image`, and an
unwired Output still returns `None`. Multiple Outputs may have different dimensions in one graph; each
keeps its own evaluated array in the window cache. The window status bar now reports the active
composite's actual `width × height` (previously the source `image.size_text`), while the Composite
facts panel already reports the active composite's dimensions and viewer count; selecting another
Output switches facts, canvas preview, and Save to that viewer's own raw composite. `_write` passes
that raw array untouched to `save_composite`, so PNG/EXR files decode at the evaluated composite size.
The recipe schema is unchanged and makes no single-source-dimension claim. `widgets.images.rgba_to_qimage`
now materialises non-contiguous views and returns a null QImage for empty arrays, keeping canvas node
previews safe for extreme aspect ratios (`1×1000`, `1000×1`) and empty composites; `docs/compositor.md`
documents the actual-dimension viewer/facts/status/save behaviour.

Tests: `tests/test_compositor_domain.py` gains the three WP3-6 core functions
(`test_evaluate_and_evaluate_all_preserve_explicit_dimensions`,
`test_multiple_viewers_may_have_different_dimensions`,
`test_recipe_and_evaluate_all_keep_actual_shapes`); `tests/test_compositor_window.py` gains
`test_window_canvas_facts_status_and_save_use_composite_dimensions`,
`test_multiple_viewers_facts_and_canvas_report_each_active_viewer_dimensions`,
`test_save_uses_active_viewer_composite_not_other_viewer` and
`test_canvas_thumbnail_handles_extreme_aspect_and_empty_safely`. `tzero-mcp` `audit_code_quality` on
`evaluate.py` reported T-001/T-002 PASS, T-003 verified, and one pre-existing T-004 NoDocstring on
`_compute`.

### Verification (WP3-6)
```
.venv/bin/pytest -q tests/test_compositor_domain.py    # 60 passed (57 prior + 3 WP3-6 core functions)
.venv/bin/pytest -q tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_window.py                     # 142 passed, 1 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 444 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

* **WP3-7 (`67b6492`) — structured diagnostic model and shape-failure contract** — new Qt-free
  `fractalchemy/compositor/diagnostics.py` defines the single frozen `EvaluationDiagnostic(severity,
  node_id, kind, title, message, detail="", fatal=False)` record and `EvaluationError(diagnostic)`
  (its string includes severity, title, node id, message and original detail). `evaluate` and `nodes`
  import that shared model; no duplicate definitions exist. `GraphEvaluator(graph, image, source_path="",
  frame=0, *, isolate=False, diagnostics=None)` now accepts a diagnostics list/callable sink, records
  structured warnings from `EvalContext.record_diagnostic` (stamped with the current node id/title),
  and is strict by default: processor exceptions, non-positive/over-limit explicit dimensions,
  malformed/missing/wrong-channel/wrong-type outputs and shape failures raise `EvaluationError` with
  node identity and preserved exception detail. Legacy `evaluate`/`evaluate_all` signatures stay strict
  and unchanged. With `isolate=True`, each failing node emits one diagnostic per evaluation, adds its id
  to `failed_nodes`, and returns typed context-domain safe defaults (transparent `(H, W, 4)` image, zero
  masks/scalars/depths/vectors/colours), keeping downstream nodes, other branches and viewers alive;
  memoisation guarantees a shared failing node with multiple viewers emits one diagnostic and runs once.
  `process_node` validates every declared output key, `Value` type, channel count/rank and non-empty
  shape, while `Graph.validate()` stays a separate list of structural strings. The window now evaluates
  through `GraphEvaluator(..., isolate=True)` instead of blanking every viewer on any error, shows
  diagnostic node title/id/message in status and facts, and lists Validation and Diagnostics as separate
  labelled Facts groups; `PropertiesPanel.set_diagnostics` / `diagnostics_text()` / `diagnostic_label`
  surface the selected node's diagnostics. `docs/compositor.md` documents the diagnostic and
  shape-failure contract and lists the new module.

Tests: `tests/test_compositor_domain.py` gains the eight WP3-7 functions
(`test_diagnostics_module_is_qt_free_single_model`,
`test_strict_evaluate_raises_evaluation_error_for_processor_failure`,
`test_strict_evaluate_raises_for_invalid_resize_and_malformed_shape`,
`test_isolated_evaluation_records_diagnostic_and_keeps_other_viewers`,
`test_isolated_safe_default_preserves_domain_and_downstream_shape`,
`test_clean_graph_has_no_diagnostics`, `test_validation_problems_stay_separate_from_records`,
`test_duplicate_failure_for_same_node_not_emitted_twice_in_one_evaluation`);
`tests/test_compositor_window.py` gains
`test_window_shows_diagnostic_and_keeps_unaffected_viewer_previewable` (status/facts/properties
diagnostic display, unaffected viewer exact pixels, separate Validation/Diagnostics groups and a
`QTimer.singleShot(0, ...)` responsiveness check). `tzero-mcp` `audit_code_quality` on
`diagnostics.py` and `evaluate.py` initially flagged new missing docstrings; after adding them both
files report T-001/T-002/T-003/T-004 clean with 0 smells.

### Verification (WP3-7)
```
.venv/bin/pytest -q tests/test_compositor_domain.py               # 68 passed (60 prior + 8 WP3-7 functions)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 453 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/pytest -q tests/test_compositor_docs.py tests/test_compositor_domain.py   # 72 passed
.venv/bin/ruff check .                                            # All checks passed!
```

* **WP3-8 (`6c0f98c`) — document domain policies and verify WP3** — `docs/compositor.md` now documents the five
  raster policies (`inherit`, `generator`, `explicit`, `combine`, `data`) and their resolution rules; adds
  an explicit-geometry formula/default table for `crop`, `resize`, `reformat`, `rotate90`, `tile` and
  `border_extend` (`MAX_IMAGE_DIMENSION` 8192, clamped crop bounds, exact resize/reformat sizes, mirror
  tile formula, border pads); states the generator reference-resolution rule (source/reference resolution,
  never inheriting or being resized by an unrelated Resize); provides the compact combine
  `domain_input`/socket table (`bg`, `b`, `a`, `image_a`, `r`, `h`, `input`, `input1`) plus the primary
  input socket rule and `fit_aux_inputs` behaviour; records the intentional dimension/appearance change
  and migration note for old graphs relying on implicit stretching; and describes structured diagnostic
  and shape-failure reporting. `tests/test_compositor_docs.py` gains the two pinned WP3-8 tests
  (`test_wp3_docs_document_domain_policies_and_dimension_nodes`,
  `test_wp3_task_state_log_and_verification_command`), which also validate explicit dimension formulas,
  defaults, the combine table and absence of stale output-stretching claims.

### Verification (WP3-8 / WP3 exit)
```
.venv/bin/pytest -q tests/test_compositor_domain.py    # 68 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_domain.py tests/test_compositor_alpha.py tests/test_compositor_typed.py
# 273 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 455 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/pytest -q tests/test_compositor_docs.py tests/test_compositor_domain.py   # 74 passed
.venv/bin/ruff check .    # All checks passed!
```

WP3 exit criteria verified: explicit geometry preserves output dimensions through evaluation, viewers
and save; inherit nodes preserve input dimensions; generators use the source/reference domain and never
inherit a resized canvas; combine domain sockets are documented and tested; shape failures and other
evaluation problems are reported as structured diagnostics, separate from `validate()` strings.

## Compositor WP4 — colour, Read Image, frames and source migration (complete)

Branch `compositor`, tasks from `plans/compositor-tasks.md` against the pinned contract in
`plans/compositor-tests.md`. WP4 made colour parameters linear at consumption, Read Image paths resolve against
the source with load diagnostics, Time emit the evaluation frame plus a stored offset, the window gained a
session frame control, source switches clear undo/redo and diagnostics became visible in the UI. Completed tasks:

* **WP4-1 (`732eff1`) — decode colour parameters from sRGB display to linear at consumption** —
  `fractalchemy/compositor/nodes.py::_colour` now delegates directly to `colour.decode_colour_param`, so all
  colour-parameter consumers (`_tint`, `_split_toning`, `_gradient_map`, `_drop_shadow`, `_stroke`,
  `_chroma_key`, `_color`, `_gradient`, `_checker`, `_grid_node`, `_bricks`, `_shape` and `_color_ramp`)
  receive linear float32 RGBA rather than display-coded `/255` values. `parse_colour` and `_normalise_colour`
  remain display-coded for the UI, graph validation and stored `#rrggbb` / `#rrggbbaa` values. The new
  `to_colour` conversion (exported from `nodes` and `fractalchemy.compositor`) returns already-linear colour
  socket components unchanged, preventing a second transfer; the `color` node preserves explicit `#rrggbbaa`
  alpha while six-digit hex still uses its separate alpha parameter. `drop_shadow` gained a display-coded
  `color` parameter (default `#000000`) whose RGB is decoded once into the shadow. `_color_space` remains an
  explicit image conversion through the shared helpers and is not automatically inserted or double-applied.
  `docs/compositor.md` records the intentional appearance change: `#808080` is consumed as linear RGB
  `≈0.2158605`, `#000000` and `#ffffff` stay exact, storage/editor round-trip stays display hex, and old
  display-coded mid-tone graphs intentionally render darker.

Tests: `tests/test_compositor_colour.py` gains `test_colour_node_and_ramp_linearise_display_hex`,
`test_all_colour_param_consumers_use_linear_decode`,
`test_colour_consumers_do_not_double_decode_or_display_lookup`,
`test_colour_defaults_and_validation_preserved`, and a reusable `eval_processor` helper;
`tests/test_compositor_window.py` gains `test_colour_editor_round_trips_display_hex`.
`tzero-mcp` (`build_ast_snapshot`, `audit_code_quality`, `analyze_change_impact`) rebuilt the 1,338-module
index and reported T-001/T-002/T-003 pass with no new security or architectural-boundary findings; the
remaining `nodes.py` T-003/T-004 docstring/argument smells are pre-existing and unrelated to this change.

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

WP4-1 exit criteria verified: shared EOTF decoding happens once per colour parameter; black/white endpoints
stay exact; `#rrggbbaa` alpha is preserved; numeric/socket colours are not double-decoded; display-coded
storage, validation and the Properties-panel editor are unchanged; and `_color_space` performs one explicit
image transfer only.

* **WP4-2 (`a499dea`) — resolve Read Image paths relative to the source and surface load diagnostics** —
  `fractalchemy/compositor/nodes.py::_read_image` resolves the stored path parameter through the new
  `_resolve_read_image_path` helper without ever rewriting it: `Path(raw).expanduser()` is used as-is when
  absolute, otherwise relative paths resolve against `Path(context.source_path).parent` when a source is
  loaded and `Path.cwd()` otherwise. An empty path returns transparent zeros at the context domain with no
  diagnostic and no `load_image` call. Missing, unreadable, directory and decoder failures
  (`ImageLoadError`, `OSError`, `ValueError`) and invalid/empty decoded rasters (`_read_image_pixels_ok`)
  now record exactly one structured `EvaluationDiagnostic` (kind `"read_image"`, severity `error`,
  `fatal=True`, naming node id/title, the resolved path and the reason, with the original exception detail)
  via `_read_image_diagnostic` and raise `EvaluationError`; isolated evaluation substitutes transparent
  defaults at the context domain so other branches still render, and strict `evaluate` / `evaluate_all`
  raise. Successful loads are cached by resolved path per context — the cache key remains
  `str(path.resolve())`, keeping the pinned domain-test contract — and failures are never negatively
  cached, so a file created after a failure loads on the next evaluation. The window already evaluates
  isolated (WP3-7) and displays diagnostics in facts/status/Properties; Browse stores the absolute chosen
  file and the typed relative parameter stays relative until then. `docs/compositor.md` records the
  resolution order, the stored-parameter rule and the diagnostic contract.

Tests: `tests/test_compositor_typed.py` updates the pinned
`test_read_image_node_is_optional_and_degrades_to_transparent` (WP4-2/WP8-3 ledger: diagnostic plus
transparent `(12, 16, 4)` alpha-0 output via the isolated evaluator, original function name retained) and
gains `test_read_image_relative_path_resolves_against_source_directory`,
`test_read_image_tilde_and_empty_path_behavior`,
`test_read_image_missing_corrupt_and_unreadable_files_record_diagnostics` (missing/corrupt/directory/
unreadable/malformed-decode, with the permission case skipped where permissions are not enforced),
`test_missing_read_image_file_created_later_is_not_negatively_cached` and
`test_read_image_valid_behaviour_preserved_context_dims`; `tests/test_compositor_window.py` gains
`test_window_shows_read_image_error_in_facts_and_properties_and_browse_keeps_absolute`. The pre-existing
`test_read_image_resamples_to_context_domain_and_caches` passes unchanged (same resolved-path cache key).

### Verification (WP4-2)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 466 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-2 exit criteria verified: relative Read Image paths resolve against the source directory (cwd when no
source is loaded), absolute paths and `~` work and the stored parameter is never rewritten; empty paths are
transparent with no diagnostic of any severity and no file access; missing/unreadable/corrupt/directory/
malformed inputs each emit one diagnostic and degrade to transparent output at context dimensions without
crashing, while other branches stay previewable; a file created after a failure is not negatively cached;
one `load_image` call serves one resolved path per job/context; and the window shows the message in
facts/status and the selected node's Properties, with Browse storing the absolute chosen file.

* **WP4-3 (`94fea65`) — wire diagnostics through the evaluator and window UI** — the single shared
  `EvaluationDiagnostic` model (WP3-7) now carries every evaluation failure end to end with no second
  record type: Read Image load failures (`kind "read_image"`, WP4-2), domain/shape failures and processor
  exceptions all travel through `GraphEvaluator` — strict evaluation raises `EvaluationError`,
  `isolate=True` records the diagnostic once, adds the node to `failed_nodes` and substitutes typed
  context-domain safe defaults — and `evaluate` / `evaluate_all` signatures and strict behaviour are
  unchanged. The window keeps its diagnostics-aware isolated path and now shows a concise status: a
  `"1 diagnostic"` / `"N diagnostics"` count followed by each message without its detail line, cleared
  entirely when a clean evaluation leaves nothing to report (`fractalchemy/ui/compositor/window.py::
  _evaluate`). The Facts panel keeps evaluation diagnostics in their own "Diagnostics" group, never merged
  with the "Validation" group, and Properties shows the selected node's diagnostics only; theme recolour
  re-displays both groups unchanged. `docs/compositor.md` records the status format and the two-group
  display contract.

Tests: `tests/test_compositor_domain.py` gains
`test_evaluator_transports_diagnostics_for_read_image_invalid_size_and_runtime_exception` (one isolated
job carrying `read_image` / `shape` / `processor` diagnostics with a type-identity check, transparent
defaults for every viewer and strict `EvaluationError` for each fatal case; the invalid resize dimension
is stored directly on the node because `add_node` clamps UI values); `tests/test_compositor_window.py`
gains `test_window_displays_validation_and_diagnostics_as_separate_groups`,
`test_window_status_concise_and_properties_show_selected_node_diagnostic`,
`test_window_theme_recolour_preserves_diagnostics_and_validation`,
`test_unaffected_viewer_preview_remains_after_failure`,
`test_clean_evaluation_clears_previous_diagnostics` and
`test_properties_panel_exposes_diagnostics_api_compatibly`. The pre-existing
`test_window_shows_diagnostic_and_keeps_unaffected_viewer_previewable` passes unchanged against the new
concise status.

### Verification (WP4-3)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 473 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-3 exit criteria verified: missing Read Image and shape/processor failures appear as diagnostics with
node id/title in core and UI; valid graphs produce none; multiple diagnostics coexist with a plural status;
the selected node shows only its own diagnostics; validation problems stay a separate labelled group; facts
and status update without crashing and clear on a clean evaluation; theme recolour preserves both groups;
and the unaffected viewer keeps its exact preview in isolated mode.

* **WP4-4 (`aeb6154`) — make Time nodes use evaluation frame + stored offset (migration-compatible)** —
  `time` now emits `context.frame + offset` (`fractalchemy/compositor/nodes.py::_time`): the stored
  `"frame"` parameter is an offset (missing means 0) added to the evaluation frame, removing the old
  `context.frame or 1` fallback and the stored-param-overrides-context quirk. The new-node ParamSpec keeps
  the serialised key `"frame"` — saved values remain offsets and are never rewritten — with label
  "Offset", default `0`, step `1`, integer type and the unchanged `[0, 100000]` bounds that clamp UI
  controls only; processor arithmetic itself stays unrestricted (any numeric offset/frame). A new additive
  `NodeKind.param(key)` accessor mirrors `input`/`output`. The recipe renders the retained key
  (`- Time: frame=0` / `- Time: frame=5` / `- Time: frame=7`), `GraphEvaluator` already defaulted the
  context frame to 0, and `evaluate` / `evaluate_all` thread `frame` unchanged. `docs/compositor.md`
  records the offset semantics.

Tests: `tests/test_compositor.py` gains `test_time_default_params_and_label_are_offset_zero`
(`default_params("time") == {"frame": 0}`; ParamSpec key/label/default/step/type/bounds; fresh node at
frame 0 emits 0, not 1), `test_time_emits_context_frame_plus_stored_offset` (offset 5 at frame 10 → 15;
offset 0 at frames 0/7 → 0/7; direct `-3` at frame 2 → `-1.0`; fractional 2.5 at frame 4 → 6.5; the stored
param adds to rather than overrides the context frame), `test_time_drives_downstream_output_with_evaluation_frame`
(time → colour ramp #000000/#ffffff → viewer: frame 0 black, frames 1/10 white, offset 5 at frame 2 white,
through both `evaluate` and `evaluate_all`), `test_recipe_shows_time_offset_not_frame_default` (exact
`- Time: frame=<offset>` lines; the stale default 1 never appears) and `test_time_domain_shape_follows_context`
(the scalar field keeps the context `(6, 8)` domain even with a resized branch elsewhere);
`tests/test_compositor_typed.py` gains `test_saved_v1_v2_graph_frame_key_is_offset` (v1/v2/v3 loads keep
`{"frame": 7}` as an offset, titles and unknown extra fields tolerated, serialisation round-trips the key
unchanged, evaluation at frame 3 emits 10).

### Verification (WP4-4)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 479 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-4 exit criteria verified: offset 5 with frame 10 emits 15; a default node at frame 0 emits 0 (not the
old 1); negative/non-integer direct arithmetic matches the pinned cases; saved `{"frame": 7}` graphs emit
`evaluation_frame + 7` across v1/v2/v3 with the key never rewritten; recipe lines are exact; the scalar
field follows the context domain even with a resized branch elsewhere; and downstream frame changes respond
through `evaluate` and `evaluate_all`.

* **WP4-5 (`de2ea95`) — add the current-frame control to the window and thread it through evaluation** —
  `fractalchemy/ui/compositor/window.py` gains the session frame: a compact toolbar `window.frame_spin`
  (QSpinBox, tooltip exactly "Evaluation frame", minimum 0, maximum `config.COMPOSITOR_FRAME_MAX` = 100000
  — new constant in `fractalchemy/config.py` — single step 1, default 0), the `window.frame` property and
  `set_frame`. The frame is session state, never written to QSettings. Every evaluation request now flows
  through one `_schedule_evaluation()` path arming the existing debounce timer, and `_evaluate` passes
  `frame=self._frame` into evaluation through a new `_job_runner` seam (default `_run_job`: one isolated
  pass returning `(images, diagnostics, failed_nodes)`, behaviour-identical to the previous inline
  evaluator) that WP5-5 will swap for a window-owned worker. The deterministic
  `wait_for_evaluation(timeout)` / `evaluate_sync()` seams exist under their WP5-5-owned names, so no
  competing seam was designed. A different source path resets the frame/spin to 0 before evaluating
  (`_reset_frame` in `open_with_path`); a same-path refresh keeps it; frame changes touch neither the graph
  nor its undo history; `closeEvent` stops the debounce timer. `docs/compositor.md` records the control and
  its session/reset semantics.

Tests: `tests/test_compositor_window.py` gains `test_window_has_frame_control_default_zero`,
`test_frame_change_passes_frame_to_evaluation_and_updates_time_output` (Time → colour ramp #000000/#ffffff
→ viewer; a `_job_runner` spy records the `frame` kwarg for both `set_frame(3)` and `frame_spin.setValue(4)`;
the composite equals standalone `evaluate(..., frame=n)` within 1e-5 — black at 0, white for n ≥ 1),
`test_frame_change_preserves_graph_and_undo_history` (graph `to_dict` unchanged, `can_undo` intact, undo
still reverts the earlier edit), `test_open_new_source_resets_frame_same_path_refresh_preserves` (new source
evaluates at the reset frame 0; refresh and same-path re-open keep frame 5),
`test_frame_control_no_source_and_close_clean` and `test_frame_is_session_only_and_not_persisted` (no QSettings
key containing "frame"; a reopened window starts at 0).

### Verification (WP4-5)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 485 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-5 exit criteria verified: the control exists/defaults 0 with the pinned tooltip/range/step; setting the
frame re-evaluates and changes Time-dependent output; the frame is passed to the job; graph/undo unchanged;
new source resets the frame to 0 before evaluating while same-path refresh preserves it; no source and close
are clean (timer stopped); and the frame is session-only with no QSettings frame key.

* **WP4-6 (`b8ac29d`) — clear undo/redo history when the source image switches** — the contradiction is
  resolved in favour of the D8/plan decision: `fractalchemy/compositor/document.py::set_source_path`
  keeps the current graph (and the window persists it under the new path as before) but now clears
  `_undo` / `_redo` and any pending/active gesture state (`_gesture` / `_gesture_recorded`), notifying
  listeners once so the Undo / Redo actions refresh disabled. Switching to the same path stays an
  exact-string early-return no-op that keeps the history; a switch during an open gesture closes it
  safely and later edits record fresh steps. `set_graph` already resets history (verified consistent);
  `replace_graph` keeps its pinned one-undo-step semantics (a preset load stays undoable, per the
  existing `test_replacing_the_graph_is_one_undo_step`). The misleading "the same graph, and its undo
  history, stays" comment and the `open_with_path` docstring in `fractalchemy/ui/compositor/window.py`
  are corrected. `docs/compositor.md` records the new session semantics and the toolbar frame control.

Pinned tests updated in place (names retained, docstrings reference the ledger):
`tests/test_compositor.py::test_setting_a_new_source_keeps_the_graph_and_its_history` (asserts the graph
is kept but `can_undo`/`can_redo` are false) and
`tests/test_compositor_window.py::test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path`
(the old `can_undo` assertion replaced by the cleared-history assertion).
New tests: `tests/test_compositor.py` gains `test_set_source_path_keeps_graph_and_clears_undo_redo_and_notifies`
(graph kept, history cleared, exactly one notification, undo/redo False, fresh history works),
`test_set_source_path_same_path_is_noop_keeps_history` (no listener call, history intact; a non-identical
string is a real switch — exact comparison), `test_set_source_path_closes_pending_gesture_safely`
(gesture state cleared, `end_gesture` safe, fresh steps record normally) and
`test_replace_graph_and_set_graph_also_clear_history`; `tests/test_compositor_window.py` gains
`test_window_source_switch_keeps_setup_disables_undo_and_cannot_restore_old_edits` (setup kept and
persisted under the new path, undo/redo actions disabled, old edits unrestorable, old path's stored graph
neither deleted nor clobbered) and `test_fresh_open_without_keep_graph_still_resets_graph_and_history`
(B's stored graph wins over a fresh default, history cleared, frame/spin reset to 0, A's stored setup
untouched).

### Verification (WP4-6)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 491 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-6 exit criteria verified: after editing on source A then switching to B with keep_graph, the node setup
remains and persists to B while `can_undo`/`can_redo` are false and undo cannot restore A's edits; the
listener fires exactly once; a same-path switch is an early-return no-op preserving history; a pending
gesture closes safely; `open_with_path(B, keep_graph=False)` loads B's stored graph (or a fresh default),
clears history and resets the frame, leaving A's stored graph unchanged; both pinned test names are
retained with updated assertions and docstring ledger notes.

Next task: **WP4-8** — document colour/frame/source changes and migration notes (WP4).

* **WP4-7 (`d72fbca`) — update Facts/Properties UI for diagnostics, frames, and honest save wording** — the
  facts panel now names the source path in the source block (`FactsPanel.set_source` gains a `path`
  parameter; a load error still replaces the whole block), always names the active Output
  (`showing <b>Output</b>` even with a single viewer), shows the current evaluation frame (`Frame N`;
  `set_composite` gains a `frame` parameter) and keeps the honest save wording (scene-linear float
  OpenEXR; display-referred 16-bit for LDR) with no stale 16-bit-display save claim.
  Selecting another Output refreshes the facts and the status bar through a new `_refresh_status`
  seam (called from `_on_selection_changed` and after each evaluation) without any evaluation pass.
  Validation and diagnostics stay in separate labelled groups; `docs/compositor.md` records the new
  facts content.

New tests (pinned names, all in `tests/test_compositor_window.py`):
`test_facts_panel_reports_source_path_error_actual_composite_frame_and_separate_groups` (source path in
facts, actual composite dims, always-named viewer, Frame 0 → Frame 5 after `set_frame(5)`, honest
wording, missing source replaces stale facts, distinct Validation/Diagnostics headings),
`test_facts_set_diagnostics_and_properties_diagnostic_display_for_missing_read_image` (relative path,
reason, node id and title in facts and Properties; stored param stays relative; healthy selection
clears both), `test_theme_recolour_preserves_facts_diagnostics_and_validation` (both groups survive
theme and direct recolour), `test_undo_redo_and_evaluate_do_not_lose_or_duplicate_diagnostics`
(exactly one diagnostic across edit/undo/redo/evaluate; node removal clears it; healthy branch stays
previewed) and `test_multi_viewer_active_label_and_dims_in_facts` (two viewers of different
dimensions; facts and status follow the selection with a `_job_runner` spy proving no evaluation
call).

### Verification (WP4-7)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 496 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4-7 exit criteria verified: facts report the source path, the composite's actual `W × H`, the
always-named active viewer and the frame; a missing source replaces stale facts with the load error;
validation problems and diagnostics appear under distinct headings; the missing Read Image diagnostic
names path/reason/node in facts and Properties and a healthy selection clears them; recolour preserves
both groups; undo/redo/evaluate neither lose nor duplicate diagnostics and node removal clears them;
selection switches facts/status without an evaluation call.

* **WP4-8 (`9c5d216`) — document colour/frame/source changes and migration notes** —
  `docs/compositor.md` gains a **"WP4 changes and migration notes"** section that states each intentional
  WP4 user-visible change exactly once (the WP2 alpha correction and WP3 dimension change stay in their own
  sections; WP8-3 will consolidate everything into the final migration section): colour parameters are stored
  display-coded and linearised at consumption (`#808080` → linear `≈0.2159` / about `0.216`, white/black
  endpoints unchanged, nothing rewritten — the migration is purely at consumption); Read Image relative paths
  resolve against the source directory with the stored parameter never rewritten and a missing/unreadable or
  undecodable file recorded as one `read_image` diagnostic; Time keeps the `"frame"` key as an offset
  (default 0) and emits `context.frame + offset` while the toolbar frame control (default 0) is session state
  that is never persisted and resets on a different source path; switching the source keeps the graph but
  clears undo/redo (a same-path refresh keeps the history); and diagnostics are visible in the status bar,
  the facts panel ("Diagnostics" group separate from "Validation") and Properties. The colour paragraph now
  carries the approximate linear values beside `≈0.2158605`, the alpha section's dangling "WP4
  colour-and-appearance notes" cross-reference points at the new section, and the Files listing describes
  `tests/test_compositor_docs.py` as the WP1–WP4 documentation checks. `README.md` adds the
  colour-linearisation sentence to the Linear light bullet, a new **Frame and Time** bullet, Read Image
  resolution/diagnostics wording in the Refresh bullet and the undo-reset note in Persistence. No stale
  "silent transparent fallback" or "undo history stays" claims remain in docs, README or tests.

New tests (pinned names, in `tests/test_compositor_docs.py`):
`test_wp4_docs_describe_colour_frame_read_image_undo_and_diagnostics` (token checks on `docs/compositor.md`:
`#808080` with the approximate `0.216`/`0.2159` linear values, display-coded/linearised-at-consumption with
unchanged white/black endpoints, Read Image relative resolution/stored-unchanged/diagnostics, Time
`context.frame + offset` with default 0 and `frame_spin` session state, source switch keeps the graph but
clears the history, diagnostics UI groups, the migration-section heading and its cross-reference, and the
absence of the two stale claims) and `test_wp4_task_state_log_and_verification` (the WP4 completion log with
its verification command and result, the colour/frame/undo decisions, both pinned-test updates recorded with
their original function names retained — `test_read_image_node_is_optional_and_degrades_to_transparent` for
WP4-2 and the two source-switch history tests for WP4-6 — and the §1.5 pinned-ledger rows owned by WP4-2 and
WP4-6).

### Verification (WP4-8)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_colour.py tests/test_compositor.py \
    tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_compositor_domain.py
# 257 passed, 1 skipped (skip is the optional OpenEXR on-disk dtype check)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py
# 498 passed, 6 skipped (skips are the optional OpenEXR on-disk dtype checks)
.venv/bin/ruff check .    # All checks passed!
```

WP4 exit criteria verified: the linear colour numeric test pins the display→linear decode (`#808080` →
`≈0.2158605`), a missing Read Image file records its diagnostic while other outputs stay previewable, the Time
node emits `frame + offset` and old graphs migrate at frame 0 with the frame control default 0, and the
source-switch undo test pins the cleared history; the docs/README now describe every implemented control, key
and limitation, and each intentional appearance change is stated once with cross-references. WP4 is complete.

Next task: **WP5-1** — add the core snapshot evaluation job, cancellation, and result model.

## Compositor WP5 — asynchronous, incremental evaluation (WP5 complete)

* **WP5-1 (`36eb5f5`) — core snapshot evaluation job, cancellation and result model** —
  `fractalchemy/compositor/evaluate.py` adds `EVALUATION_VERSION = 1`, `EvaluationResult` (dataclass fields
  `images`, `diagnostics`, `failed_nodes`, `graph`, `source_token`, `frame`, `completed`, `cancelled`) and
  `evaluate_job(graph, image, *, source_path="", frame=0, cache=None, cancel=None, diagnostics=None,
  source_token=None)`. `EvaluationCancelled` is defined once in `fractalchemy/compositor/diagnostics.py` (the
  shared diagnostic module; no duplicate diagnostic class in `evaluate.py`) and re-exported from
  `evaluate.py` and the core package together with the job/result names. The job is Qt-free and synchronous;
  it snapshots the graph via a dict round-trip and copies the input image array at job start, evaluates every
  reachable node once in topological order with per-node `node_id -> output dict` memoisation (not per-socket),
  and copies each rendered viewer array so results never share buffers with the caller, input or cache.
  Isolated per-node failures record one structured `EvaluationDiagnostic`, add the node to `failed_nodes` and
  substitute typed safe defaults at the context domain while unaffected branches/viewers still render; an
  optional `diagnostics` sink (list-like or callable) receives forwarded records while `result.diagnostics` is
  the job's own list. A shared upstream node feeds multiple viewers or a failing downstream branch at most
  once. Unwired viewers produce `None`, graphs with no viewers/empty graphs return empty images/diagnostics
  with `completed=True`, and evaluation emits no validation-problem diagnostics. Legacy `evaluate` /
  `evaluate_all` keep their signatures, return values and strict `EvaluationError` behaviour, delegating with
  isolation off and no cache.

  Cancellation is checked at job start, immediately before each node computation, and immediately before
  pulling each connected input link in declaration order; a truthy `cancel()` aborts before the action, and
  the pinned Input→exposure→invert→viewer order is exactly 8 checks (job start; Input node; exposure node;
  exposure input pull; invert node; invert input pull; viewer node; viewer input pull). `EvaluationCancelled`
  raised by the callable or a processor is caught at the job boundary and returns the uniform cancelled
  result (`cancelled=True, completed=False, images={}, diagnostics=[], failed_nodes=frozenset()`) echoing the
  snapshot graph, `source_token` and `frame`; no diagnostic or exception escapes. User code inside a
  processor is not interrupted. `EvalContext` gains a `cancel` callable field with `cancelled()` /
  `check_cancel()` hooks.

  New `fractalchemy/compositor/cache.py` is introduced ahead of WP5-2 to provide the `NodeCache` /
  `CacheStats` / `fingerprint_node` seam required by this task's cache copy-isolation test: bounded exact
  byte-budget LRU with deep-copied `get`/`put`, no module-global state, and canonical SHA-256 node
  fingerprints over kind, canonical params, declared input-socket fingerprints in declaration order,
  source token/shape, frame, domain, muted flag (read tolerantly via `getattr` until WP5-4 adds the field)
  and version. `evaluate_job` uses that cache when supplied, keys entries by fingerprint, skips caching
  failed/tainted branches and leaves `cache=None` as per-job memoisation only (no cache object allocated).
  No probe/proxy fields or UI/async-window changes are included (WP5-5/WP5-6 own those).

New tests (`tests/test_compositor_async.py`, 11 pinned functions collecting 14 cases):
`test_evaluation_version_and_result_fields`,
`test_job_snapshot_is_isolated_from_original_graph_mutation`,
`test_job_isolated_failure_records_diagnostic_and_failed_nodes_while_others_render`,
`test_legacy_evaluate_and_evaluate_all_stay_strict`,
`test_cancellation_checked_before_node_and_before_input_pull` (parametrised `stop_at` in `{1, 4, 6, 8}`
plus the always-False 8-call assertion), `test_cancellation_exception_produces_cancelled_result`,
`test_shared_upstream_computed_at_most_once_across_viewers`,
`test_shared_upstream_memoized_once_when_downstream_branch_fails_or_is_muted` (failing-downstream branch now;
muted subcase is extended with WP5-4 mute semantics), `test_unwired_viewer_and_empty_graph_are_safe`,
`test_result_arrays_are_copy_isolated_from_cache_and_future_jobs` and
`test_job_returns_typed_diagnostic_identity`.

### Verification (WP5-1)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py
# 14 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py
# 511 passed, 7 skipped (6 optional OpenEXR checks + 1 no-OpenGL check)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` audit (`audit_code_quality`, architecture): `evaluate.py`, `cache.py` and `diagnostics.py` report
0 smells, T-001/T-002/T-003/T-004 clean; `nodes.py` and `tests/test_compositor_async.py` retain only
pre-existing/test-style missing-docstring smells, with T-001/T-002 passing. WP5-1 exit criteria verified:
snapshot/input/result/cache copy isolation, isolated failure diagnostics with safe defaults, exact
cancellation checkpoint order and exception handling, shared-upstream once-only evaluation, safe
unwired/empty graphs, legacy strictness and typed diagnostic identity. WP5-1 is complete.

* **WP5-2 (`86c3fd9`) — bounded session cache with upstream fingerprints** —
  `fractalchemy/config.py` adds the session budget constant `COMPOSITOR_CACHE_BYTES = 256 * 1024 * 1024`
  (sum of stored output array bytes; no QSettings key). The `NodeCache` / `CacheStats` / `fingerprint_node`
  contract introduced in `fractalchemy/compositor/cache.py` is now pinned by its full matrix: negative limits
  raise `ValueError`, frozen `CacheStats(entries, bytes, limit_bytes)` reports exact `value.array.nbytes`
  accounting with no mapping overhead or module-global state, `put`/`get` deep-copy every output array and
  dictionary (mutating either caller or returned data never alters cached entries), hits and successful puts
  refresh LRU recency, adding an item evicts LRU entries until the exact byte bound fits (an item exactly
  equal to the limit is stored after eviction), an oversized item leaves all existing entries untouched, and
  limit 0 stores nothing. `clear()` resets entries/bytes while echoing the configured limit.

  The canonical SHA-256 fingerprint (64 lowercase hex chars) is verified over kind, canonical params
  (`sort_keys=True`, compact ASCII JSON so insertion order is irrelevant, booleans and integers differ),
  declared input sockets in declaration order with absent/`None` sharing the distinct null sentinel and empty
  string differing, source token (JSON-compatible values plus stable `repr` fallback objects), source shape,
  frame, domain (`None` allowed), `bool(node.muted)` (read via `getattr` until WP5-4 adds the field), and
  version. Node ids, positions/titles, extra undeclared input keys and unrelated metadata are excluded.
  Unicode/nested/tuple/list/float/bool parameter objects hash deterministically without raising, and string,
  int and tuple source tokens produce distinct digests.

  Job integration tests pin shared-cache branch reuse with processor counters: changing only the invert
  branch recomputes invert while exposure stays cached, changing exposure recomputes exposure while invert
  stays cached, outputs match uncached references within `1e-6`, and all keys stay within budget. One fresh
  setup per mutation verifies invalidation for frame, source shape, explicit resolved domain shape (crop
  parameters changing output dimensions with the unrelated sibling branch reused), muted toggle (exercised
  through `GraphEvaluator` until WP5-4 adds `GraphNode.muted` persistence/bypass) and source-token change;
  stale outputs are never returned. Context-wide changes (`source_token`, `source_shape`, `frame`) are
  conservatively part of every node fingerprint, while local domain/mute edits keep the unrelated sibling
  cached. Source identity is the token, not a pixel hash: identical pixels with different tokens allocate
  separate entries, while the same token/shape serves cached results even after external pixel replacement
  (reload must mint a new token); str, int and tuple tokens all work. `evaluate_job(..., cache=None)` is
  pixel- and diagnostics-identical to the cached job, computes a shared upstream once per job, never
  allocates a `NodeCache`, and legacy `evaluate` / `evaluate_all` allocate none either.

New tests (`tests/test_compositor_async.py`, 9 pinned WP5-2 functions collecting 13 cases; the module now has
27 cases): `test_fingerprint_canonical_key_order_and_absent_inputs`,
`test_fingerprint_changes_for_source_frame_shape_domain_muted_and_version`,
`test_fingerprint_handles_odd_params_deterministically`,
`test_cache_put_get_lru_byte_bound_and_copy_isolation`,
`test_cache_oversized_item_and_limit_edge_cases`, `test_cache_reuses_unaffected_branch_across_jobs`,
`test_cache_invalidation_on_frame_domain_shape_muted_source_token` (5 parametrised mutations),
`test_source_token_identity_not_pixel_hash` and `test_disabled_cache_path_matches_uncached_results`.

### Verification (WP5-2)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py
# 27 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py
# 524 passed, 7 skipped (6 optional OpenEXR checks + 1 no-OpenGL check)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` audit (`audit_code_quality`, architecture): `cache.py` and `config.py` report 0 smells with
T-001/T-002/T-003/T-004 clean; `tests/test_compositor_async.py` reports only test-style missing-docstring
smells with T-001/T-002 passing. WP5-2 exit criteria verified: exact byte-budget LRU and edge cases, copy
isolation, canonical fingerprint matrix, independent-branch reuse, invalidation on every pinned mutation,
token-not-pixel source identity, and uncached/cached equivalence. WP5-2 is complete.

* **WP5-3 (`6d0fb22`) — parameter-aware lazy Switch evaluation and validation** —
  `fractalchemy/compositor/nodes.py` adds and exports `required_inputs(kind, params=None)`: unknown kinds
  raise `KeyError`, `switch` / `switch_data` return exactly `(f"input{index}",)` for the clamped
  `min(4, max(1, int(index)))` (missing params default 1), and other kinds return declared required sockets in
  declaration order (`combine_rgba -> ()`, `mix/porter_duff -> ("fg","bg")`, `exposure -> ("input",)`,
  `z_combine -> ("image_a","depth_a","image_b","depth_b")`, `luma_key` declared required sockets), with specs,
  defaults and socket keys unchanged. `CompositorGraph.validate()` uses the helper: unselected switch sockets are
  optional and a missing selected socket produces one problem naming the node title/id and socket key (viewer
  messages retain the "Output node has no input" wording).

  `GraphEvaluator` pulls and fingerprints only the active switch branch (`_evaluation_input_keys` keeps all
  declared sockets for other nodes so optional masks/clean plates/scalars still flow): unselected wired
  branches are never pulled or processed in strict `evaluate`, `evaluate_all`, isolated `evaluate_job` or cached
  runs, and `evaluate_job` only traverses active links from viewers. Changing the switch index changes its
  fingerprint and invalidates cached output while unrelated branch entries stay reusable. A missing selected
  socket never falls back: strict evaluation raises `EvaluationError` with a node-local
  `EvaluationDiagnostic(kind="missing_input", severity="error", fatal=False, node_id=switch.id, title=...)` and a
  message naming the selected socket; isolated evaluation records it once, adds the switch id to `failed_nodes`
  and returns typed zero defaults (`(H,W,4)` image or `(H,W)` scalar float32), so `switch_data` missing input2
  yields zeros (not input1) downstream. `docs/compositor.md` documents lazy switch validation/evaluation and the
  missing-input strict/isolated behaviour.

New tests (7 pinned functions): `test_required_inputs_matrix_for_switch_and_regular_nodes` and
`test_validation_accepts_unselected_unwired_switch_sockets_and_reports_selected` in
`tests/test_compositor_typed.py`; `test_lazy_switch_evaluates_only_selected_branch`,
`test_switch_missing_selected_socket_no_fallback_strict_and_isolated`,
`test_switch_out_of_range_index_clamps_and_matches_selected_input`,
`test_switch_cache_key_includes_selected_index_and_branch` and
`test_switch_data_lazy_validation_and_missing_default` in `tests/test_compositor_async.py`.

### Verification (WP5-3)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py \
    tests/test_compositor_typed.py tests/test_compositor_domain.py
# 136 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py
# 531 passed, 7 skipped (6 optional OpenEXR checks + 1 no-OpenGL check)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` audit (`audit_code_quality`, architecture): `evaluate.py` and `__init__.py` report 0 smells;
`nodes.py` and `graph.py` retain only pre-existing missing-docstring smells, with T-001/T-002/T-003 passing.
WP5-3 exit criteria verified: exact required_inputs matrix/clamp, parameter-aware validation, zero calls to
unselected branches (strict, cached and job), selected-branch fingerprint invalidation, and strict/isolated
missing-selected no-fallback semantics for both `switch` and `switch_data`. WP5-3 is complete.

* **WP5-4 (`0806447`) — `GraphNode.muted` bypass semantics and persistence** —
  `fractalchemy/compositor/graph.py` adds `GraphNode.muted: bool = False`, preserved by `GraphNode.copy()` and graph
  copies/replacements; `GraphNode.to_dict()` writes `"muted": True` only when true and omits the key when false,
  `GraphNode.from_dict()` reads a missing key as false, loads true/false and tolerates extra fields, graph
  serialisation remains version 2, and `CompositorGraph.from_dict()` keeps clamping params into a fresh
  `default_params(kind)`. `fractalchemy/compositor/nodes.py` adds `is_spliceable(kind)` derived from `NODE_KINDS`
  specs (known non-protected kind, exactly one input/output, both `SocketType.IMAGE`); it is exported from both
  `fractalchemy.compositor.nodes.__all__` and `fractalchemy.compositor.__all__` as the same function.
  `fractalchemy/compositor/document.py` adds `set_muted(node_id, muted)` and `toggle_muted(node_id)` via `_apply`:
  both return whether/how the state changed, record one undo step/listener call only on a real change, and refuse
  unknown/protected `input`/`viewer` ids without history or notifications.

  `fractalchemy/compositor/evaluate.py` implements mute evaluation: a connected muted spliceable node pulls its input
  and returns that exact input `Value` unchanged for its sole output with no processor call, copy, warning or cache
  write; a muted non-spliceable node does not pull inputs or invoke its processor and returns typed context-domain
  safe defaults for every declared output (image `(H,W,4)`, mask/scalar/depth `(H,W)`, vector/colour `(4,)`, all
  float32), emitting exactly one `EvaluationDiagnostic(severity="warning", kind="muted", fatal=False, node_id=...,
  title=..., message=...)` per muted node per evaluation in isolated evaluation, `evaluate_job` and any
  `GraphEvaluator` with a diagnostics sink (fan-out does not duplicate; warnings never enter `failed_nodes`); strict
  `evaluate`/`evaluate_all` return the same defaults without raising or fabricating a sink. A muted disconnected
  spliceable node returns safe defaults plus one `kind="muted"` warning mentioning the missing/disconnected input in
  isolated evaluation and is not failed; strict evaluation raises `EvaluationError` with a `missing_input` diagnostic
  just like an unmuted disconnected node (strict evaluation now enforces missing required inputs before running a
  processor). `CompositorGraph.validate()` is unchanged by mute. `NodeCache` gains `discard(key)`; muting a
  connected spliceable node discards its unmuted cached entry so a stale output is never returned and unmuting
  recomputes. `docs/compositor.md` documents mute semantics, defaults/warnings, strict/isolated behaviour,
  validation invariance, cache invalidation and the schema-v2 `muted` key omission/loading rule.

  Pinned-test updates recorded with original function names retained:
  `test_cache_invalidation_on_frame_domain_shape_muted_source_token` now asserts the muted spliceable branch
  bypasses the processor and returns the exact source input instead of expecting a processor call; the existing
  `test_shared_upstream_memoized_once_when_downstream_branch_fails_or_is_muted` is extended with muted downstream
  spliceable and non-spliceable subcases (shared upstream still runs once; bypass has no warning; non-spliceable
  returns defaults with one muted warning). New pinned tests (8 functions): in `tests/test_compositor_typed.py`,
  `test_graph_node_muted_default_copy_and_serialisation`,
  `test_document_set_muted_toggle_undo_redo_noop_and_protected` and
  `test_is_spliceable_predicate_matches_specs_for_every_kind`; in `tests/test_compositor_async.py`,
  `test_muted_spliceable_node_bypasses_processor_without_warning`,
  `test_muted_non_spliceable_warns_and_returns_safe_typed_defaults_isolated`,
  `test_muted_warning_strict_vs_sink_behaviour`,
  `test_muted_disconnected_spliceable_default_and_validation_unchanged` and
  `test_muted_state_in_validation_cache_fingerprint_and_roundtrip` (including save/load graph and preset
  round-trips, old dict without `muted` loading false, and document undo/redo). `GraphCanvas`/UI mute controls remain
  deferred to WP7-6.

### Verification (WP5-4)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py \
    tests/test_compositor_typed.py tests/test_compositor_domain.py tests/test_compositor.py
# 184 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py
# 539 passed, 7 skipped (6 optional OpenEXR checks + 1 no-OpenGL check)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` audit (`audit_code_quality`, architecture): `evaluate.py`, `cache.py` and `__init__.py` report 0 smells
with T-001/T-002/T-003/T-004 clean; `graph.py`, `document.py` and `nodes.py` retain only pre-existing
missing-docstring smells; the two test files report only test-style missing-docstring/excessive-line smells with
T-001/T-002 clean. WP5-4 exit criteria verified: spec-derived spliceability, bit-identical muted bypass with no
processor/copy/warning, typed safe defaults with one warning per muted node and fan-out deduplication, strict-vs-sink
warning behaviour, disconnected strict raise vs isolated default/warning (validation unchanged), cache invalidation
and unmute recomputation, schema-v2 serialisation omission/loading, QSettings graph/preset persistence, document
undo/redo/no-op/protected semantics and copy preservation. WP5-4 is complete.

* **WP5-5 (`dbdad00`) — window-owned Qt worker with generation tokens** —
  new `fractalchemy/ui/compositor/worker.py` provides the widget-free `EvaluationJob(QRunnable)` /
  `EvaluationSignals(QObject)` plumbing: the job calls the injected runner off the GUI thread with plain
  graph/image/source-path/frame/cache/cancel/source-token arguments and reports an `EvaluationResult` (or an
  error-wrapped result carrying one `kind="evaluation"` diagnostic) through a signal bridge.
  `fractalchemy/ui/compositor/window.py` now owns `_timer` (single-shot, `config.COMPOSITOR_EVAL_MS`),
  `_worker_pool` (single-thread `QThreadPool`, never `QThreadPool.globalInstance()`), monotonic
  `_evaluation_generation`, `_source_token` / `cache` placeholders for WP5-6 and `_job_runner` defaulting to
  `evaluate_job`. `_schedule_evaluation()` advances the generation; `_start_job()` snapshots the graph and submits
  the job; `_apply_result(result, token)` ignores stale/closing tokens and only the newest result updates
  `_composites`, viewer QImages, `composite`, facts, diagnostics, status and actions. Worker exceptions surface as
  error diagnostics without crashing. `hideEvent` / `closeEvent` call idempotent `_cleanup_evaluation()`: stop the
  timer, advance/cancel the generation, wait for the owned pool and release the cache reference; `save_state()`
  still runs and a parented window hides. `wait_for_evaluation(timeout=5.0)` / `evaluate_sync()` remain the
  deterministic test seams. `tests/conftest.py` adds `assert_compositor_clean`, `CompositorLeakGuard`,
  `compositor_leak_guard` and `compositor_window` fixtures (private QSettings, register + teardown hide/close +
  clean assertion, no duplicated offscreen setup). `docs/compositor.md` documents the worker model, generation /
  stale-token discard, error diagnostics, cleanup and the no-sleep test seams.

  Pinned-test updates: every `_evaluate_now` call site in `tests/test_compositor_window.py` (helper plus 39 call
  sites) is replaced by `assert window.wait_for_evaluation()` / `assert reopened.wait_for_evaluation()` and the
  helper is removed; one display-transform test now patches `window_module.evaluate_job` instead of the removed
  `evaluate_all` re-export. New WP5-5 tests in `tests/test_compositor_async.py`:
  `test_worker_pool_is_window_owned_single_thread_and_not_global`,
  `test_slow_job_does_not_block_event_loop_and_newest_result_wins`,
  `test_stale_token_results_are_ignored_directly`,
  `test_stale_token_results_are_ignored_end_to_end` (parameterised over `edit_param`, `set_frame`,
  `open_with_path`, `_load_preset`, `reset_to_default`, `undo`, `redo`),
  `test_generation_advance_sets_cancel_and_cancelled_job_does_not_apply`,
  `test_job_errors_surface_as_diagnostics_and_do_not_crash_window`,
  `test_worker_executes_job_off_gui_thread_and_touches_no_widgets` (including a source scan of `worker.py`),
  `test_deterministic_seam_updates_all_pinned_callers_without_sleep`,
  `test_hide_parented_window_cleans_timers_workers_cache`,
  `test_close_then_reopen_no_pool_or_timer_leak_under_guard`,
  `test_debounce_coalesces_rapid_triggers` and `test_legacy_window_behaviour_through_new_seam`.

### Verification (WP5-5)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py \
    tests/test_compositor_typed.py tests/test_compositor_domain.py tests/test_compositor.py \
    tests/test_compositor_window.py
# 301 passed, 1 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py
# 557 passed, 7 skipped (6 optional OpenEXR checks + 1 no-OpenGL check)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` audit (`audit_code_quality`, architecture): `worker.py` reports only one missing-`__init__`-docstring
smell; `window.py`, `conftest.py` and the two test modules report only pre-existing / test-style missing-docstring
and excessive-line smells, with T-001/T-002/T-003 clean everywhere. WP5-5 exit criteria verified: window-owned
single-thread pool (not global), debounce coalescing, slow job does not block the event loop, newest result wins,
stale tokens ignored directly and end-to-end for every pinned trigger, generation advance sets cancellation and
cancelled jobs never apply, worker errors become diagnostics without crashing, the job and processors run off the
GUI thread, `worker.py` contains no widget / timer / global-pool references, parented hide and top-level close clean
timers / workers / cache idempotently, and all legacy window behaviour passes through the deterministic seams
without sleeps. WP5-5 is complete.


* **WP5-6 (`144ab77`) — wire session cache lifecycle and invalidation into the window** —
  `fractalchemy/ui/compositor/window.py` now owns one `NodeCache(config.COMPOSITOR_CACHE_BYTES)` on
  `window.cache` and passes the same object through every `EvaluationJob` (no module-global cache).
  Reloading a source through `_read_source` / `open_with_path` / `refresh` increments the monotonic
  `_source_token` and clears the existing cache in place before scheduling, so input pixels and dependents are
  recomputed while the `NodeCache` identity survives. `fractalchemy/compositor/document.py` tracks graph-replacement
  count in `replace_graph`, and the window's `_on_changed` clears the existing cache in place whenever that shared
  path fires: successful `_load_preset`, `reset_to_default` and future import/recover actions all clear the cache
  and advance `_evaluation_generation`; undo/redo and ordinary edits retain entries and rely on fingerprint
  invalidation. Active Output selection (`canvas.select`) updates `_active_viewer_id`, `window.composite`, facts,
  status and canvas QImage from stored `_composites` without scheduling a job, and `_write` forwards the raw active
  composite directly (no proxy). `_cleanup_evaluation()` releases cache ownership (`window.cache is None`);
  `bring_to_front()` allocates a fresh bounded cache when a hidden window is reopened. `docs/compositor.md`
  documents the window-owned session cache, source-token/clear invalidation, graph-replacing clears, active-viewer
  no-reevaluation path, raw-composite save and cleanup ownership release.

  New WP5-6 tests in `tests/test_compositor_async.py`:
  `test_window_owns_session_cache_passed_to_every_job`,
  `test_window_reuses_cached_unaffected_branch_across_edits`,
  `test_source_reload_invalidates_input_and_dependents`,
  `test_frame_and_source_shape_changes_never_show_stale_cache` and
  `test_graph_replacing_actions_advance_generation_and_clear_cache_or_invalidate` (parameterised over
  `_load_preset`, `reset_to_default`, `open_with_path` and the shared `replace_graph` path).
  New WP5-6 tests in `tests/test_compositor_window.py`:
  `test_active_viewer_selection_updates_composite_without_reevaluation` and
  `test_cache_cleanup_releases_ownership_and_save_uses_raw_composite`.

### Verification (WP5-6)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py \
    tests/test_compositor_typed.py tests/test_compositor_domain.py tests/test_compositor.py \
    tests/test_compositor_window.py
# 312 passed, 1 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py
# 568 passed, 6 skipped (6 optional OpenEXR checks)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` audit (`audit_code_quality`, architecture): `window.py`, `document.py` and both test modules have
T-001 (secrets) and T-002 (boundaries) clean; remaining findings are pre-existing docstring/excessive-line test
style and pre-existing missing docstrings on existing helpers. WP5-6 exit criteria verified: window owns one bounded
`NodeCache` passed to every job with no module-global instance, unaffected branch reused across edits by processor
call counts with uncached-equivalent outputs, source reload/refresh/reopen increments `_source_token`, clears the
same cache object in place, reloads `load_image` and shows new pixels, frame/source-shape/resize changes never show
stale cache, every graph-replacing action clears the cache in place, advances generation and discards the old slow
job, active viewer selection updates composite/facts/QImage/save target without job scheduling, and cleanup releases
ownership while save receives the raw active composite without mutating the cache. WP5-6 is complete.

* **WP5-7 (`6c76eec`) — document asynchronous evaluation, caching, lazy Switch, and mute (WP5)** —
  `docs/compositor.md` now documents the complete WP5 architecture: the window-owned single-thread worker pool
  (never `QThreadPool.globalInstance()`), snapshot evaluation jobs with generation and source-token checks that
  discard stale results, the debounce/evaluation lifecycle at `config.COMPOSITOR_EVAL_MS` (120 ms), and the
  cooperative cancellation caveat (checked per node and per input pull, not inside C or SciPy calls). It records
  per-node memoisation (explicitly not per socket), lazy Switch required sockets and validation with no fallback to
  another wired branch, muted spliceable bypass rules (exact input Value, no processor call/copy/diagnostic) and
  warning/defaults for muted non-spliceable or disconnected nodes. The bounded LRU session cache is documented with
  its `config.COMPOSITOR_CACHE_BYTES` = 268435456 byte / 256 MiB budget, deep-copied arrays, fingerprint fields
  (`kind`, canonical `params`, ordered input fingerprints, source token and shape, `frame`, `domain`, `muted`,
  `version`), in-place invalidation on source reload/reload token and graph replacement, no QSettings cache keys,
  the `wait_for_evaluation` / `evaluate_sync` deterministic test seams with no sleeps, and the deferred draft proxy
  preview (no proxy path; save writes the raw active composite). `TASK_STATE.md` records WP5 completion with the
  worker, cache, lazy Switch, mute, teardown guard (`compositor_leak_guard` / `assert_compositor_clean`),
  cooperative-cancellation and no-sleeps decisions. New pinned doc checks in `tests/test_compositor_docs.py`:
  `test_wp5_docs_document_async_cache_switch_mute_and_no_proxy` and
  `test_wp5_task_state_log_and_verification_command`.

### Verification (WP5-7 / WP5 exit)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py \
    tests/test_compositor_window.py tests/test_compositor_typed.py tests/test_compositor.py \
    tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_domain.py \
    tests/test_compositor_docs.py tests/test_final_render.py
# 570 passed, 6 skipped (6 optional OpenEXR checks)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py \
    tests/test_compositor.py tests/test_compositor_typed.py tests/test_compositor_window.py
# passed
.venv/bin/ruff check .    # All checks passed!
```

WP5 exit criteria verified: window-owned worker pool and deterministic test seams deliver off-GUI-thread snapshot
evaluation with generation/source-token discard, cooperative cancellation, teardown guard cleanup, session cache
reuse/invalidation and bounded memory, parameter-aware lazy Switch validation/evaluation, and muted bypass/warning
semantics with raw-composite output and no proxy path. WP5 is complete.

## Compositor WP6 — portable graphs, reusable effects and built-in looks (WP6 complete)

* **WP6-1 (`c11b79f`) — finalise graph schema v3 with optional metadata and split strict/tolerant readers** —
  `CompositorGraph.to_dict()` now emits schema version 3 with the exact top-level keys
  `{"version", "counter", "title", "nodes", "links"}`, node keys `{"id", "kind", "x", "y", "params", "title",
  "muted"}` (on-disk `"title"` remains the dataclass `title_override`, and `muted` is always a bool) and link keys
  `{"source", "target", "source_socket", "target_socket"}`. `CompositorGraph.title` defaults to `""` and is
  preserved by `copy()`, `to_dict()`, `from_dict()`, document `replace_graph()` and undo/redo snapshots. The
  tolerant `CompositorGraph.from_dict()` stays in use for QSettings graphs, presets, document undo/redo and copies:
  it loads v1/v2/v3 data, ignores unknown extra fields, skips malformed nodes/links, accepts the legacy node
  `title_override` alias only when `"title"` is absent (`"title"` wins when both exist), coerces non-string
  titles to `""`, defaults missing muted to `False`, migrates v1 socket-less links onto the primary image sockets,
  and sets `_counter = max(counter, max node-id suffix)`. The new strict `parse_graph_strict(data_or_json)`
  (exported from `fractalchemy.compositor`) accepts only exact schema-v3 mappings or JSON strings and raises
  `ValueError` with a clear reason for malformed JSON/scalars/non-objects, missing or extra top-level/node/link
  keys, wrong version/counter/title/list types (including bool for numeric fields), duplicate/empty node ids,
  unknown kinds, non-finite or bool coordinates, unknown or invalid params (missing declared params filled from
  defaults; ParamSpec type/range/enum/colour/text/file validation), non-string titles or non-bool muted, missing
  nodes/sockets, incompatible sockets, self-links, cycles and duplicate target sockets. It never returns a partial
  graph or mutates input, deliberately leaves connectivity checks (`graph.validate()`) to callers that require a
  runnable graph, and is not used by QSettings, presets, undo or document copies.

  Existing schema-version assertions were updated deliberately: `tests/test_compositor_typed.py` pinned
  `test_serialisation_keeps_every_socket_and_round_trips` now asserts `version == 3` and the exact new keys, the
  WP5-4 mute serialisation test now expects always-present `muted`, and the frozen default graph in
  `tests/test_compositor_domain.py` is v3 (`title: ""`, every node `muted: False`). New WP6-1 tests in
  `tests/test_compositor_typed.py`:
  `test_schema_v3_exact_shape_keys_and_full_roundtrip`,
  `test_graph_title_api_copy_replace_and_default_empty`,
  `test_v1_v2_fixtures_load_with_defaults_and_tolerant_malformed_skip`,
  `test_tolerant_from_dict_accepts_title_override_alias`,
  `test_document_undo_redo_replaces_preserve_v3_metadata`,
  `test_parse_graph_strict_accepts_valid_v3_and_returns_independent_graph`,
  `test_parse_graph_strict_rejects_each_malformed_shape_without_partial_graph` and
  `test_strict_reader_does_not_apply_to_qsettings_undo_tolerance` (monkeypatches strict parsing to explode while
  document undo, preset/graph persistence tolerance and corrupt-entry skipping still pass). New preset round-trip
  coverage `test_preset_round_trip_preserves_v3_metadata` in `tests/test_compositor.py` pins graph title, node title,
  mute state, params and complete v3 equality. `docs/compositor.md` documents the exact v3 shape, tolerant versus
  strict reader split, alias precedence, v1 migration and connectivity boundary.

### Verification (WP6-1)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py
# 579 passed, 6 skipped (6 optional OpenEXR checks)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_typed.py \
    tests/test_compositor_domain.py -k "serialisation or muted or wp61 or schema or title or v1_v2 or tolerant or parse_graph or document_undo"
# 12 passed, 103 deselected
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_typed.py \
    tests/test_compositor_domain.py tests/test_compositor_docs.py
# 166 passed
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` context/audit (`build_project_context` tree, `audit_code_quality` on `graph.py` and
`tests/test_compositor_typed.py`): T-001 security and T-002 boundaries clean, no hallucinated interface
contracts; only pre-existing missing-docstring smells in `graph.py` plus test-style missing-docstring and
long-test-function smells in the test module. WP6-1 exit criteria verified: v3 round-trip preserves graph/node
metadata, params, counter and links; tolerant reader loads v1/v2 fixtures, accepts the title alias with `title`
precedence and skips malformed entries; strict reader accepts valid dict/JSON and rejects each malformed shape
with `ValueError` without partial results; document undo/redo/replace and QSettings/presets stay tolerant and
never call the strict reader. WP6-1 is complete.

* **WP6-2 (`d983bd1`) — embed machine-readable graph JSON in PNG, EXR and SVG and read it back** — the shared
  `SaveOptions.graph_json` field is now forwarded by `save_image`/`save_linear_image` and the compositor save path:
  PNG writes an additional `tEXt` chunk keyed `fractalchemy_graph` (`png_tiff.GRAPH_KEY`, ASCII, via optional
  `png_bytes`/`write_png` argument) alongside the unchanged recipe chunk; OpenEXR writes the `fractalchemy:graph`
  attribute alongside recipe attributes; SVG appends an exact second comment
  `<!--fractalchemy_graph\n{svg_json}\n-->` immediately after the recipe comment, with every ASCII hyphen in
  `svg_json` escaped as `\u002d` so XML comments never contain `--`. Empty `graph_json` produces byte-identical
  PNG/EXR/SVG output with no graph metadata, and recipe-only formats (TIFF/JPEG/WebP/AVIF/HEIF/JXL/BMP) never carry
  or parse a graph. `render/output.py::read_embedded_graph_json` extracts the raw metadata string whenever present
  (including malformed JSON) or `None` for absent/unsupported formats without touching recipe readers;
  `compositor/io.py::read_embedded_graph` strictly parses via `parse_graph_strict`, requires `validate() == []`, and
  returns `(graph, None)` or `(None, error_text)` without raising or falling back to recipe metadata (absent and
  unsupported messages contain "no embedded graph"/"unsupported" plus format details). `save_composite` gained the
  additive keyword `*, graph_json=""` and embeds it on both LDR and linear paths; `window._write` forwards
  `graph_json=json.dumps(document.graph.to_dict(), sort_keys=True, ensure_ascii=True)` alongside the six positional
  arguments, and existing window save tests now accept keyword forwarding. `docs/compositor.md` documents the
  metadata matrix, escaping, reader contract and unchanged recipe/absent behavior.

  New WP6-2 tests: in `tests/test_final_render.py`
  `test_save_options_graph_json_default_forwarding_replace`,
  `test_embedded_graph_matrix_png_exr_svg_roundtrip_unicode`,
  `test_embedded_graph_absent_no_byte_change_and_reader_none`,
  `test_read_embedded_parameters_first_comment_behaviour_unchanged` and
  `test_graph_json_title_with_xml_comment_double_hyphen_roundtrips`; in new `tests/test_compositor_io.py`
  `test_recipe_only_formats_return_none_and_keep_recipe` and
  `test_malformed_embedded_graph_json_rejected_by_strict_parser`; in `tests/test_compositor_window.py`
  `test_save_composite_embeds_graph_json_for_compositor_saves`.

### Verification (WP6-2)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_io.py tests/test_final_render.py \
    tests/test_compositor_window.py -k "graph_json or embedded_graph or recipe_only or malformed_embedded or first_comment or save_options_graph_json or save_composite_embeds"
# 9 passed, 162 deselected
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py
# 587 passed, 6 skipped (6 optional OpenEXR checks)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_format_entries.py
# 9 passed
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` context/audit (`build_project_context` and `audit_code_quality` over the workspace): T-001 security
(0 secrets) and T-002 architectural boundaries clean; only pre-existing missing-docstring/test-style smells reported
(e.g. existing `compositor/io.py::_write_store`) plus new tests' long-test/style smells; no new contract violations
or hallucinated interfaces. WP6-2 exit criteria verified: graph JSON round-trips in PNG/EXR/SVG including unicode
and `"--"` titles with valid XML, recipes remain readable and first-comment-only, absent graph_json leaves bytes
unchanged and readers return None/no-graph error, recipe-only formats return None/unsupported without parsing
recipe as graph, malformed present metadata is returned raw and rejected by the strict parser and compositor
reader without exceptions, and direct/window compositor saves embed the exact canonical graph JSON keyword. WP6-2
is complete.

* **WP6-3 (`aa0705d`) — implement `.fcomp.json` graph export/import with validation and UI actions** —
  `compositor/io.py` now defines and exports `GRAPH_FORMAT = "fractalchemy-compositor-graph"` and
  `GRAPH_FORMAT_VERSION = 3` (both in `__all__`). `export_graph(path, graph)` serialises the exact
  `{"format","version","graph"}` envelope as UTF-8 canonical JSON (`sort_keys=True`, `ensure_ascii=True`, compact
  separators, no trailing newline) to a temporary file in the destination directory, flushes/fsyncs/closes it and
  atomically `os.replace`s the target; on any error it removes the temp file, re-raises unchanged and leaves any
  existing target byte-identical. It never calls `validate()` or touches Read Image paths, and repeated exports of
  the same graph are byte-identical. `import_graph(path)` reads UTF-8, parses JSON, requires exactly the three
  envelope keys, the exact format marker, integer `3` version (booleans and strings rejected) and a JSON-object
  `graph`, reconstructs through `parse_graph_strict` (never tolerant `from_dict`) and requires `validate() == []`;
  malformed/envelope/version/graph/validation failures raise `ValueError` naming the category, IO errors propagate
  as `OSError`, and nothing is mutated. The window gained a **Graph** menu with `export_graph_action`
  ("Export Graph…") and `import_graph_action` ("Import Graph…") using the exact filter
  `Compositor graph (*.fcomp.json)` (`window.GRAPH_FILTER`); export appends `.fcomp.json` only when absent, writes
  the current document graph and sets status starting "Exported", with cancel silent and errors showing one warning
  plus error status without touching the graph/selection; import strictly validates before replacing, calls
  `document.replace_graph` (one undo step, redo cleared, older history reachable), relies on the normal document
  callback for persistence under the current source path and evaluation, and sets status starting "Imported";
  cancel is silent and parse/IO/validation errors warn once and leave graph, undo/redo stacks, selection, QSettings
  and evaluation untouched. `docs/compositor.md` documents the Graph files UI and the strict envelope/atomic-write
  rules.

  New WP6-3 tests: in `tests/test_compositor_io.py`
  `test_export_graph_writes_deterministic_v3_envelope_and_import_roundtrips`,
  `test_import_graph_rejects_malformed_wrong_format_version_and_invalid_graph` and
  `test_export_graph_io_error_leaves_no_partial_file`; in `tests/test_compositor_window.py`
  `test_window_import_replaces_graph_one_undo_step_persists_and_refreshes`,
  `test_window_import_error_leaves_graph_history_selection_and_settings_untouched`,
  `test_window_export_writes_current_graph_extension_and_handles_errors` and
  `test_fcomp_constants_extensions_and_presets_unchanged`.

### Verification (WP6-3)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_io.py tests/test_compositor_window.py \
    -k "export_graph_writes_deterministic or import_graph_rejects or export_graph_io_error or window_import_replaces or window_import_error or window_export_writes or fcomp_constants"
# 31 passed, 106 deselected (3 core tests incl. 20 rejection cases + 8 window cases)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py
# 618 passed, 6 skipped (6 optional OpenEXR checks)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` context/audit (`build_project_context` and `audit_code_quality` over the workspace): T-001 security
(0 secrets) and T-002 architectural boundaries clean; only pre-existing missing-docstring/test-style smells reported;
no new contract violations or hallucinated interfaces. WP6-3 exit criteria verified: export/import round-trips every
field with deterministic bytes and the exact v3 envelope; malformed JSON, wrong shapes/keys/format/versions,
direct graph dicts, unknown kinds, bad links, duplicate ids, cycles, invalid params/enums/colours and validation
failures are rejected without altering the file; IO failure cleans temp files and preserves existing targets;
window import is one undo step with persistence/evaluation/status, export appends the extension only when absent,
and cancel/error paths leave graph, history, selection, settings and evaluation untouched while presets stay
unchanged. WP6-3 is complete.

* **WP6-4 (`e59dfe1`) — implement the effect fragment structure and core extract/apply operations** —
  new `fractalchemy/compositor/effects.py` defines `EFFECT_FORMAT = "fractalchemy-compositor-effect"`,
  `EFFECT_FORMAT_VERSION = 1`, `EFFECT_EXTENSION = ".fxe.json"`, the fixed virtual boundary ids/kinds/titles
  (`__input__`/`__effect_input__`/"Input"/`{}` and `__output__`/`__effect_output__`/"Output"/`{}`) and
  `EffectFragment` (exact top-level schema keys, v3 node/link keys, strict `from_dict`/`validate`, fresh `to_dict`
  copies). Validation requires exactly one virtual input and output with image boundary sockets, at least one
  real node, non-protected real kinds in `NODE_KINDS` (not Input/Viewer), unique ids, complete strictly typed
  params, known compatible sockets, no cycles, one virtual-input link to a real Image input and one real Image
  output link into the virtual output, and every real node reachable from the input or a source generator and
  able to reach the output; muted nodes and scalar/utility chains are accepted. `extract_effect(graph, node_ids, *,
  name, title=None, description="")` uses the selected induced subgraph, requires exactly one external incoming
  and one external outgoing boundary link (raising `ValueError` naming direction/count otherwise), preserves
  internal links/params/title/muted, translates real positions so min x/min y are 0, defaults title to name and
  description to `""`, and validates before return. `apply_effect_to_graph(graph, fragment, link)` validates the
  fragment, live link, source/target Image sockets and resulting unique target sockets/acyclicity before any
  mutation; it allocates fresh kind-counter ids via the graph counter, deep-copies params/title/muted, places
  nodes relative to the target, remaps internal links and boundary wiring in place of the removed original link,
  commits counter/nodes/links atomically and returns inserted ids in fragment order. `document.apply_effect(link,
  fragment)` wraps `apply_effect_to_graph` in one undo step with one listener notification and raises without
  history mutation on invalid input. `fractalchemy.compositor.__init__` exports `EffectFragment`, `extract_effect`
  and `apply_effect_to_graph`.

  New WP6-4 tests in `tests/test_compositor_effects.py`:
  `test_effect_fragment_to_from_dict_and_validation_roundtrip`,
  `test_effect_validation_rejects_each_invalid_structure` (37 parameterized invalid cases),
  `test_extract_effect_two_node_and_multi_input_selection`,
  `test_extract_effect_rejects_zero_or_multiple_boundaries_and_disconnected`,
  `test_apply_effect_to_graph_fresh_ids_positions_links_and_independence`,
  `test_apply_effect_invalid_link_or_fragment_leaves_graph_unchanged` (7 cases),
  `test_document_apply_effect_one_undo_step_redo_and_listener` and
  `test_effect_apply_preserves_muted_and_utility_nodes`.

### Verification (WP6-4)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_effects.py
# 50 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py
# 668 passed, 6 skipped (6 optional OpenEXR checks)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` context/audit (`build_project_context` and `audit_code_quality` over the workspace): T-001 security
(0 secrets) and T-002 architectural boundaries clean; only pre-existing missing-docstring/test-style smells reported.
WP6-4 exit criteria verified: effect fragment schema round-trips exactly and rejects malformed virtual boundaries,
protected/unknown kinds, duplicates, bad params, missing/unknown sockets, incompatible types, cycles, boundary
counts and disconnected nodes; extraction preserves induced links/titles/muted/params with relative positions and
rejects zero/multiple boundaries or disconnected/protected/unknown selections; apply allocates fresh ids,
deep-copies mutable fields, rewires the original link and leaves graph/counter/history untouched on every invalid
link or fragment; one document undo step restores the exact pre-apply graph and redo restores the result; muted
and scalar utility chains validate and evaluate through `evaluate_job`. WP6-4 is complete.

* **WP6-5 (`3a32c90`) — add built-in effects package data and loader** —
  added four packaged effect files under `fractalchemy/compositor/builtin_effects/`
  (`black-and-white.fxe.json`, `crisp-detail.fxe.json`, `soft-bloom.fxe.json`, `warm-film-grade.fxe.json`),
  each validated through `EffectFragment` with nonempty unique names/titles/descriptions and real removable nodes
  only (Black & White, Crisp Detail, Soft Bloom, Warm Film Grade). `effects.py` now exposes
  `_load_builtin_directory(directory)` (reads every `*.fxe.json` in sorted file-name order via `iterdir`/
  `read_text`, validates each with `EffectFragment.from_dict` plus `validate()`, raises `ValueError` naming the file
  for malformed JSON/UTF-8/schema/validation and for empty directories, and lets missing/read errors propagate),
  `builtin_effects()` (loads package data via
  `importlib.resources.files("fractalchemy.compositor").joinpath("builtin_effects")`, fresh objects, no cwd
  dependency, no writes), `load_effect_file(path)` (UTF-8 strict JSON then `EffectFragment.from_dict`; missing
  path/directory IO errors propagate; parse/schema/validation errors raise `ValueError` naming the path),
  `save_effect_file(path, fragment)` (validates first, canonical UTF-8 `sort_keys=True, ensure_ascii=True,
  separators=(",", ":")` with no trailing newline, temp file in destination directory + fsync + `os.replace`,
  cleanup on failure, exact path only) and `ensure_effect_extension(path)` (unchanged for case-sensitive
  `.fxe.json`, else appends to the full name). `fractalchemy.compositor.__init__` exports `builtin_effects`,
  `load_effect_file`, `save_effect_file` and `ensure_effect_extension`. `docs/compositor.md` documents the effect
  fragment schema, extract/apply semantics, file API and the built-in ids/titles/descriptions (WP6-8 sync).

  New WP6-5 tests in `tests/test_compositor_effects.py`:
  `test_builtin_effects_are_deterministic_nonempty_and_fully_populated`,
  `test_every_builtin_validates_and_applies_to_synthetic_wire_independently`,
  `test_builtin_loader_reads_package_data_not_cwd_and_corrupt_directory_fails_loudly`,
  `test_effect_file_load_save_roundtrip_extension_and_strict_validation` and
  `test_builtin_effect_metadata_available_for_docs_sync`.

### Verification (WP6-5)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_effects.py
# 55 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py
# 673 passed, 6 skipped (6 optional OpenEXR checks)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` context/audit (`build_project_context` and `audit_code_quality` over the workspace): T-001 security
(0 secrets) and T-002 architectural boundaries clean; only pre-existing missing-docstring/test-style smells reported.
WP6-5 exit criteria verified: at least four built-ins load deterministically in sorted file-name order from package
resources independent of cwd, validate, apply independently and return fresh objects with no file writes; directory
loading fails loudly naming corrupt/empty cases; `load_effect_file`/`save_effect_file` round-trip canonical
deterministic bytes and reject invalid input before touching existing targets, with atomic-replace failures cleaning
up temp files; extension handling is exact and case-sensitive. WP6-5 is complete.

* **WP6-6 (`5245b92`) — add apply-effect and import-effect UI actions (no save selection yet)** —
  `GraphCanvas` now exposes `selected_link` and `select_link(link) -> bool`: unknown links return False without
  touching selection, valid links clear node selection and emit `selection_changed(None)` once only when the
  selection actually changed; node selection clears the selected wire and `clear_selection` covers both;
  link/context deletion clears or restores selection around the document edit, and Ctrl+right-drag cut clears a
  selected wire before removing links so menu enablement refreshes. `CompositorWindow` adds `effects_menu` with one
  action per built-in in `builtin_effects()` order (text = fragment `title`, `data()` = fragment `name`), a
  separator, and `import_effect_action` ("Import Effect…"); built-ins and import are enabled iff
  `canvas.selected_link is not None` and refresh on selection/document changes. The canvas context menu adds an
  `Effects` submenu with the same built-ins, separator, and `Import Effect…` under the same enabled rule while
  retaining node/link actions; no Save Selection as Effect action exists until WP7-8. `apply_effect_fragment(fragment)`
  returns None with status `"Select a wire to apply an effect"` when no wire is selected; otherwise it calls
  `document.apply_effect(link, fragment)` (core validation before mutation), selects inserted ids via
  `canvas.set_selection(inserted)` with the primary last, sets status starting `"Applied"`, returns inserted ids,
  and lets the existing document listener persist/re-evaluate. Core `ValueError` errors warn once with the reason,
  put the reason in status, and leave graph, undo/redo, counter, selection/link, QSettings and evaluation untouched.
  `Import Effect…` opens `QFileDialog.getOpenFileName` with `Effect files (*.fxe.json)`, loads via
  `load_effect_file`, applies through the same path, is silent on cancel, and warns once on load/apply errors with
  state unchanged. `docs/compositor.md` documents the Effects menu, context submenu, enabled rule, apply/import
  behavior, error/cancel semantics and deferred Save Selection as Effect.

  New WP6-6 tests in `tests/test_compositor_window.py`:
  `test_selected_link_accessor_select_link_and_context_menu_effect_actions`,
  `test_apply_builtin_effect_to_selected_wire_one_undo_persist_selects_and_evaluates`,
  `test_apply_imported_effect_valid_and_invalid_cancel`,
  `test_apply_effect_without_wire_and_disabled_actions_noop` and
  `test_apply_effect_core_error_before_mutation_reports_status` (parameterized: scalar-boundary link and cyclic
  fragment).

### Verification (WP6-6)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_window.py tests/test_compositor_effects.py
# 172 passed, 1 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py
# 679 passed, 6 skipped (6 optional OpenEXR checks)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` context/audit (`build_project_context` and `audit_code_quality` over the workspace): T-001 security
(0 secrets) and T-002 architectural boundaries clean; only pre-existing missing-docstring/test-style/complexity smells
reported, with no new contract violations or hallucinated interfaces. WP6-6 exit criteria verified: wire selection,
window menu and context submenu actions/order/text/data/enablement work with no save-selection action; applying a
built-in or imported effect splices fresh nodes in one undo step, selects inserted nodes with primary last,
persists and re-evaluates; malformed/unknown-kind/scalar/cyclic/incompatible errors warn once with reason and leave
graph, undo/redo, counter, selection/link, QSettings and job count unchanged; dialog cancel is silent; Input→Viewer
is a valid protected apply target; existing canvas cut/rewire/context tests remain green. WP6-6 is complete.

* **WP6-7 (`226e66f`) — recover an embedded graph from a saved image through the UI/API** —
  `compositor/io.py::read_embedded_graph` (WP6-2) is the strict core reader and is unchanged: `.png` / `.exr` /
  `.svg` only (case-insensitive), absent/empty metadata → "no embedded graph", strict parse plus `validate() == []`,
  unsupported formats named, read failures report the path, never recipe fallback, never raises, never mutates.
  `CompositorWindow` adds `recover_graph_action` ("Recover Graph from Image…") in the Graph menu and
  `_recover_graph()`: `QFileDialog.getOpenFileName` with caption "Recover Graph" and
  `RECOVER_FILTER = "Compositor images (*.png *.exr *.svg)"` (no other image extensions); cancel is silent; a
  reader error shows `QMessageBox.warning` once with the reason and status "Recover failed: …" leaving graph,
  undo/redo, counter, selection/link, QSettings, timer and evaluation untouched; success replaces via
  `document.replace_graph` (one undo step), resets derived views through the new shared
  `_reset_after_graph_replace()` (also used by `_import_graph`, behaviour unchanged), persists under the current
  source path and re-evaluates through the document listener, with status starting "Recovered". Recovery is
  explicit-only: `open_with_path` never reads embedded graphs. `docs/compositor.md` documents the action, filter,
  one-undo/persist/evaluate behaviour, explicit-only rule and error semantics.

  New WP6-7 tests: in `tests/test_compositor_io.py`
  `test_read_embedded_graph_core_returns_graph_or_error_without_recipe_fallback` (valid PNG/EXR/SVG unicode
  round-trip without file mutation, recipe-only `<flame>` no-fallback, malformed JSON / unknown kind /
  validates-fail errors, missing files, directory, unsupported suffixes). In `tests/test_compositor_window.py`
  `test_window_recover_recovers_png_exr_svg_as_one_undo_step_and_persists` (parameterized png/exr/svg: exact
  graph fields, one undo step, undo/redo, QSettings, re-evaluation, caption/filter, "Recovered" status),
  `test_recover_errors_and_cancel_leave_graph_history_selection_settings_untouched` (parameterized no-metadata /
  recipe-only / malformed / invalid-graph / unsupported / missing / cancel: warning once with reason, full state
  snapshot unchanged, no jobs, no files written), `test_recover_file_filter_supported_formats_and_no_auto_recovery`
  (filter/caption capture, silent cancel, `open_with_path` on an embedded PNG never auto-recovers, explicit action
  works afterwards) and `test_recovered_graph_muted_title_counter_roundtrip_evaluates` (title/counter/muted node
  round-trip, WP5-4 muted pass-through, fresh ids above the recovered counter, undo toggling and re-recovery).

### Verification (WP6-7)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_window.py -k recover
# 12 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py
# 692 passed, 6 skipped (6 optional OpenEXR checks)
.venv/bin/ruff check .    # All checks passed!
```

`tzero-mcp` context/audit (`build_project_context` and `audit_code_quality` over the workspace): T-001 security
(0 secrets) and T-002 architectural boundaries clean; only pre-existing missing-docstring/test-style/complexity
smells, no new contract violations. WP6-7 exit criteria verified: PNG/EXR/SVG recovery round-trips the full v3
graph (nodes/links/positions/params/titles/muted/counter/title) as one undo step with persistence and
re-evaluation; absent/recipe-only/malformed/invalid/unsupported/missing inputs warn once with a clear reason and
leave graph, history, selection, counter, QSettings and job count unchanged; dialog cancel is silent; the filter
lists only the three supported formats; `open_with_path` never auto-recovers; no leaks. Note: `git push origin`
(now) fails because every local SSH key authenticates as the `obsidian-vault-backup` deploy key; pushes go through
`git -c credential.helper='!gh auth git-credential' push https://github.com/who8mypnuts/Fractalchemy.git compositor`
until the deploy key is fixed. WP6-7 is complete.

* **WP6-8 — document schema v3, metadata matrix, export/import/effects, and record WP6 completion** —
  `tests/test_compositor_docs.py` gains the two pinned WP6 doc checks:
  `test_wp6_docs_document_schema_v3_metadata_matrix_and_effects` (schema-v3 exact top-level/node keys with the
  `title` / `title_override` alias, tolerant `from_dict` vs strict `parse_graph_strict`, `compositor/graphs` and
  `compositor/presets` unchanged, the `.fcomp.json` envelope `fractalchemy-compositor-graph` version 3, the exact
  PNG/EXR/SVG metadata matrix with `fractalchemy_graph` / `fractalchemy:graph` / `<!--fractalchemy_graph` keys and
  recipe-only TIFF/JPEG/WebP/AVIF/HEIF/JXL/BMP never carrying graph JSON, the `.fxe.json` fragment format with
  version 1, virtual I/O, fresh ids, one undo step and the one-in/one-out boundary rule, built-ins as validated
  package data that is never written, explicit-only recovery, and the WP7-8 Save-Selection-as-Effect deferral) and
  `test_wp6_task_state_log_and_docs_builtin_names_synchronised` (this WP6 log records wp6-1–wp6-8 with the
  verification suites and exit criteria; the docs table lists every `builtin_effects()` name/title and every
  built-in validates). `docs/compositor.md` already documented all of it across WP6-1–WP6-7, so no doc changes were
  needed; the WP6 heading is now marked complete.

### Verification (WP6-8 / WP6 exit)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_final_render.py
# 316 passed, 6 skipped (6 optional OpenEXR checks)
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py   # 12 passed
.venv/bin/ruff check .    # All checks passed!
```

WP6 exit criteria verified: schema v3 round-trips through QSettings, `.fcomp.json` and PNG/EXR/SVG embedded
metadata with strict readers rejecting malformed input without mutation; graph export/import and effect
extract/apply behave as pinned (validation before mutation, fresh ids, one undo step, virtual I/O); built-ins load
from package data and validate; embedded-graph recovery is explicit-only and recipe metadata is never parsed as a
graph. WP6 is complete; WP7-1 (display-transform selector) is next.

## Compositor WP7 — inspect viewer and editor conveniences (WP7 complete)

* **WP7-1 — add the shared display-transform selector and wire viewer/LDR export** (impl `18d9bcc`) —
  `CompositorWindow` gains the visible toolbar combo `display_transform_combo` (object name pinned), populated
  from `colour.display_transform_ids()` in registry order with `display_transform_label(id)` text and the id as
  item data; `currentIndexChanged` delegates to `set_display_transform`, which now also syncs the combo, persists
  through the shared `save_display_transform` helper on every change (unknown ids resolving to sRGB), follows the
  future inspect viewer via a guarded `_inspect_viewer` attribute, and re-renders the canvas previews from the
  stored raw arrays without touching the evaluation generation, the debounce timer, the job runner, the graph,
  undo or the graph/preset settings keys. `_load_settings` mirrors the persisted id into the combo (blocked
  signals, no write on load). New `tests/test_compositor_inspect.py` pins the five WP7-1 contracts: registry
  population and setting reflection (default window shows only *Standard sRGB*), preview/LDR update without
  evaluation (canvas matches `to_display_rgba8`, raw composites unchanged, a raising runner never invoked, 16-bit
  PNG matches `to_display_uint16`, EXR planes identical under both transforms), persistence with unknown-id
  fallback, async results applied through the selected transform exactly once, and no graph/undo/settings side
  effects. `docs/compositor.md` documents the selector.

### Verification (WP7-1)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_inspect.py   # 5 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_window.py    # 129 passed, 1 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py
# 699 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-1 is complete; WP7-2 (the dedicated inspect viewer widget) is next.

* **WP7-2 — build the dedicated inspect viewer widget** (impl `79a3099`) —
  New `fractalchemy/ui/compositor/inspect.py` with `InspectViewer(QWidget)`: sides **A** (source Input) and
  **B** (Output composite) hold raw linear `(H, W, 4)` references (`(0, 0, 4)` counts as None, other shapes
  raise), each with an independent fit/100% rect (`min` scale centred + pan; `QRectF` mapping, pixel-centre
  `image_to_widget` / nearest `widget_to_image` in logical coordinates). Channel views `RGB/R/G/B/A/Luma` — RGB
  and alpha use the pinned `to_display_rgba8` quantisation, single channels are opaque grays, Luma is Rec.709 on
  the raw linear RGB passed through the display transform as grey (HDR clips only at quantisation). The fixed
  16-pixel checker (`CHECKER_LIGHT`/`CHECKER_DARK`, theme-independent) covers the viewport with the active side
  alpha-composited into its rect. Conversions cache per `(side, array identity, transform id)` — first request
  converts all six channel views once (`conversion_count`), repeats/repaints/grab/channel switches reuse, a new
  array identity converts again, a None side clears its entries; `set_display_transform`/`set_channel`/`set_ab`/
  `set_zoom_mode` validate against the registry/pinned modes and raise `ValueError`. The module never imports the
  evaluator, owns no timers, threads or pools. Seven pinned tests in `tests/test_compositor_inspect.py` cover
  geometry/pan, channels/Luma pixels, A/B independence, checker/alpha/theme repaint, cache reuse/invalidation,
  None/empty/differing dimensions and the no-graph-work/no-timers inertness (monkeypatched evaluator, source
  scan, child scan). The widget is not wired into the window yet (WP7-4).

### Verification (WP7-2)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_inspect.py   # 12 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py
# 706 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-2 is complete; WP7-3 (inspect pixel readout) is next.

* **WP7-3 — add the inspect pixel readout with linear and display values** (impl `0dcd252`) —
  `InspectViewer` gains `pixel_readout(widget_pos) -> dict` with the pinned keys `inside, side, x, y, label,
  linear, display, luma_linear, display_luma, channel, text` plus `readout_text(widget_pos)`. The readout maps
  the widget point through the floor rule of the active side (fit/100%/pan/resize all included), reports
  `linear` as unclipped HDR float RGBA from the raw array, `display` as `apply_display_transform` RGB with the
  raw alpha clipped to `[0, 1]`, `luma_linear` as Rec.709 on the raw linear RGB and `display_luma` as the
  selected transform applied to the grey linear luma (never Rec.709 of the display RGB). `label` is
  `"A (Source)"` / `"B (Output)"`; `channel` echoes the mode and the text adds that channel's display value
  (six significant digits minimum); outside the image the value fields are exactly None and the text says
  "outside". Every call computes fresh from the current raw array/transform/channel — no conversion cache, no
  evaluator, no timers or threads. Five pinned tests cover the floor mapping in both zoom modes with pan and
  resize, HDR/transform/luma ordering (including the explicit Rec.709-of-display-RGB discrimination and the
  test-invert switch), the channel/text contract, A/B labels with array/transform refresh, and the logical
  HiDPI/no-quantisation rules.

### Verification (WP7-3)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_inspect.py   # 17 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py
# 711 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-3 is complete; WP7-4 (integrating the inspect viewer into the window) is next.

* **WP7-4 — integrate the inspect viewer into the compositor window without a second evaluation** (impl `337d849`) —
  `CompositorWindow` gains the checkable `inspect_action` ("Inspect Viewer") in a new *View* menu, the lazily
  created non-modal floating `_InspectDialog` (`inspect_dialog`, parented with the `Qt.Window` flag) and its
  `inspect_viewer` child (None until first show). `show_inspect_viewer()` / `hide_inspect_viewer()` / the action
  toggle own the lifecycle; hiding the dialog (close included) unchecks the action without deleting the viewer,
  and `closeEvent`/`hideEvent` clean the dialog before the parented early return so no orphan top-level window
  survives (state saving on close is unchanged). `_update_inspect_viewer()` routes A = `window.image.pixels`
  (None before source) and B = `_composites[active_viewer().id]` (None when unwired/absent) plus the current
  transform into the viewer, and is called from `_read_source`, `_on_selection_changed`, `_apply_result`,
  `_reset_after_graph_replace` (import/recover/reset), the wrapped `_undo`/`_redo` actions and
  `set_display_transform` — always from the stored raw arrays, never calling the evaluator/job runner, advancing
  the generation, starting the debounce timer, editing the graph, adding undo entries or writing settings.
  Seven pinned tests in `tests/test_compositor_inspect.py` cover the action/dialog/viewer lifecycle and toggle,
  updates on active-viewer/transform/result/source/undo without jobs, empty/unwired/no-composite states, fully
  inert inspect interactions (counting runner + timer-start spy + graph/undo snapshots), the ignored stale async
  result with stable raw arrays after cache/composite eviction, top-level close and parented-hide cleanup with no
  orphans (leak guard, saved state, working reopen), and the transform change through the open viewer's combo.
  `docs/compositor.md` documents the viewer, its files and its test module.

### Verification (WP7-4)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_inspect.py   # 24 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py
# 718 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-4 is complete; WP7-5 (canvas multi-selection) is next.

* **WP7-5 — canvas multi-selection with one-step batch drag and delete** (impl `d0bb287`) —
  `GraphCanvas` selection becomes an ordered list (`_selected_ids`, primary always last): new `selected_ids()` /
  `selected_nodes()` / `set_selection(ids, primary=None)` (dedups preserving order, `ValueError` for unknown ids or
  an out-of-set primary, moves the primary to the end) with `selection_changed` emitting the primary (or None) once
  per transition; `.selected` stays the primary, `.select` keeps the single-node API, node selection still clears the
  selected link. Gestures: plain click replaces the selection (or promotes a member to primary), `Ctrl`+click
  appends/removes (primary = last remaining or none), `Shift`+click appends/promotes, blank click clears. Node drags
  record the press world point and every selected node's origin and apply one `CompositorDocument.move_nodes`
  (absolute positions, one `_apply`/undo step, unknown ids skipped, non-finite raises without mutation) on release —
  no movement records no history; splicing on release still merges into the same gesture. `delete_selected` calls the
  new `CompositorDocument.remove_nodes` (unique existing ids in input order, Input never removed, at most
  `viewer_count - 1` viewers removed in input order, one undo step) and reports skipped protected nodes in the
  status; duplicate stays primary-only. A document listener prunes the selection to surviving ids after every graph
  change (undo/redo/replace included), emitting at most once and nothing when unchanged. Seven pinned tests in the
  new `tests/test_compositor_editor.py` cover the click matrix and signal sequence, `move_nodes` batch/no-op/unknown/
  non-finite, the multi-drag delta with one undo/redo, multi-delete with protected skips and link cleanup, primary
  pruning after delete/undo/redo/replace plus the `set_source_path` no-signal, the primary-only duplicate policy, and
  multi-selection painting with a collapsed node. `docs/compositor.md` documents the gestures and the batch APIs.
  All 12 canonical compositor test modules plus the new one pass (725 passed, 6 skipped); ruff clean; tzero audit
  T-001/T-002 clean.

### Verification (WP7-5)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_editor.py   # 7 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py tests/test_compositor_editor.py
# 725 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-5 is complete; WP7-6 (mute/bypass UI) is next.

* **WP7-6 — mute/bypass UI, shortcut/context action, and visual state** (impl `0f6ca01`) —
  `CompositorDocument.set_muted_many(ids, muted)` changes every existing eligible (non-Input/Output) node whose
  state differs, in unique input order, as one `_apply` step; it returns the changed ids and records/announces
  nothing on a no-op. `GraphCanvas` gains the shared `mute_selection()` (target = `Mute` while any eligible selected
  node is unmuted, else `Unmute`; skips protected nodes with a status remark naming them; the selection and primary
  never change), `can_mute_selection()` / `mute_action_label()` for the UI state and `painter_state(node_id)` with
  the exact keys `selected / muted / dimmed / collapsed` (`dimmed == muted`). A bare `M` in the canvas
  `keyPressEvent` (no window-level shortcut, so text fields keep typing M) and the node context-menu action call the
  same method; the new window `mute_selected_action` lives in an *Edit* menu and its text/enabled state refreshes
  through `_refresh_actions` on every selection/document change. `cells.paint_node` fades a muted cell toward the
  canvas background (theme role, works collapsed); muted nodes stay selectable and draggable. Six pinned tests —
  three in `tests/test_compositor_editor.py` (batch order/no-op/protected/dedup with one undo step, painter state
  including light/dark palette grabs and drag/undo of a muted node, batch history accounting) and three in
  `tests/test_compositor_window.py` (M key + action + context menu with protected status, mixed-selection targeting
  and enablement refresh, and the window test proving persistence via `load_graph`, the inline bypass output,
  clean undo recomputation without a stale cache, and the muted-generator warning in diagnostics/facts — noting
  evaluation is lazy, so the generator must be reachable from an Output to warn). Canonical suite 731 passed /
  6 skipped; ruff clean; tzero audit T-001/T-002 clean.

### Verification (WP7-6)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_editor.py tests/test_compositor_window.py -k mute
# 7 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py tests/test_compositor_editor.py
# 731 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-6 is complete; WP7-7 (copy/paste of selected nodes with internal links) is next.

* **WP7-7 — copy/paste of selected nodes with internal links** (impl `c9209af`) —
  New Qt-free `fractalchemy/compositor/clipboard.py`: `selection_payload(graph, node_ids)` keeps only existing,
  non-protected nodes in requested order (deep-copied params, stored `title_override`, always-present `muted`)
  plus the links whose endpoints are both included (graph link order), returning None when nothing is copyable;
  `serialize_payload` renders canonical JSON (sorted keys, ASCII, tight separators) after validation;
  `parse_selection_payload` strips exactly one `FRACTALCHEMY_COMPOSITOR_NODES:v1\n` prefix and strictly validates
  (version, exact node/link key sets, duplicate/empty ids, unknown or protected kinds, param keys/types/ranges incl.
  colour hex and enums, finite numeric x/y, dangling/self/duplicate-target/cyclic links, unknown sockets and
  incompatible socket types via `sockets_compatible`), filling missing param keys from the kind defaults and
  deep-copying everything; `validate_payload` is the shared guard. `CompositorDocument.paste_nodes(payload, offset)`
  validates before mutating, allocates fresh ids from the graph counter, deep-copies params/title/muted, applies the
  offset, remaps internal links and inserts everything in one `_apply` step; an empty payload pastes nothing.
  Canvas: canvas-only `Ctrl`+`C`/`Ctrl`+`V` (no window-level shortcuts — editors keep their keys) copy the MIME
  type `application/x-fractalchemy-compositor-nodes+json` plus the prefixed text and reset the paste counter;
  paste reads MIME bytes or prefixed text (unmarked text ignored with a status), revalidates, pastes with
  `(32·n, 32·n)` offsets per paste, selects the fresh ids (primary last) and reports malformed payloads with a
  status while mutating nothing; the node context menu offers Copy/Paste with selection/clipboard-derived enablement,
  and copy reports skipped protected nodes. Six pinned tests (three in `tests/test_compositor_editor.py`: payload
  roundtrip/deep copy/external drop, a 36-case malformed-payload matrix refused by both parser and paste with the
  document untouched, and fresh-id/deep-copy/one-undo paste semantics; three in `tests/test_compositor_window.py`:
  the shortcut/MIME/prefix/focus/repeated-offset flow with clipboard save-restore, unmarked-text and malformed-MIME
  handling, and protected-excluding copy with independent repeated pastes). Canonical suite 737 passed / 6 skipped;
  ruff clean; tzero audit T-001/T-002 clean (clipboard.py scanned, 563 modules).

### Verification (WP7-7)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_editor.py   # 13 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py tests/test_compositor_editor.py
# 737 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-7 is complete; WP7-8 (Save Selection as Effect) is next.

* **WP7-8 — Save Selection as Effect using multi-selection** (impl `25eb9e1`) —
  New window method `save_selection_as_effect()` (shared by the new `window.save_selection_effect_action` —
  `"Save Selection as Effect…"`, Graph menu, no shortcut — and the matching canvas context-menu entry, both enabled
  iff `canvas.selected_ids()` is nonempty and refreshed via `_refresh_actions` on every selection/document change).
  Flow per the pinned contract: empty selection → status `"Select one or more nodes"` with no dialogs; the selection
  is extracted and validated **before any dialog** with `extract_effect(graph, ids, name="effect")`, so protected
  nodes, unknown ids, zero/multiple boundary links or disconnected selections warn once with the reason and mutate
  nothing; the name prompt (`QInputDialog.getText`, title `"Effect name"`) trims and uses the result as fragment
  `name`/`title` (cancel/whitespace is a silent no-op), the fragment is revalidated, the save path comes from
  `QFileDialog.getSaveFileName` with `EFFECT_FILTER` (cancel silent), is normalised with `ensure_effect_extension`
  and written by `save_effect_file` — OSError warns once, success reports a status starting `"Saved effect"` and
  changes neither graph, selection, undo history, counter nor evaluation. Canvas adds the
  `save_selection_effect_requested` signal; the WP6-6 no-save-selection assertion now expects the action in the
  node menu, and the docs replace the "deferred to WP7-8" note with the shipped feature (the docs test pins the
  new wording). Five pinned tests in `tests/test_compositor_editor.py`: availability/cancel/both-menus/
  WP6-assertion update, multi-node save writing exactly one valid `.fxe.json` (virtual boundary I/O checked) plus
  reapply-through-Import-Effect with inserted selection/one undo/redo/persistence, single-node save+apply, a
  7-case invalid matrix (protected alone/mixed, isolated generator, two incoming, two outgoing, disconnected pair)
  with the no-dialog/no-mutation proof, and the saved-file import flow with inserted-id selection and
  undo-reverts-only-the-application. Canonical suite 748 passed / 6 skipped; ruff clean; tzero audit T-001/T-002
  clean (563 modules).

### Verification (WP7-8)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_editor.py -k "save"   # 11 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_editor.py tests/test_compositor_window.py::test_selected_link_accessor_select_link_and_context_menu_effect_actions  # 25 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py tests/test_compositor_editor.py
# 748 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7-8 is complete; WP7-9 (inspect viewer / display transform / editor conveniences docs) is next.

* **WP7-9 — document the inspect viewer, display transform and editor conveniences (WP7)** (impl `346aae3`) —
  `docs/compositor.md` now documents everything WP7 introduced: the display-transform selector (shared
  `compositor/display_transform` settings key, only Standard sRGB initially, preview and LDR saves re-converted
  from the stored raw arrays without re-evaluating the graph while EXR stays scene-linear); the inspect viewer
  (*View ▸ Inspect Viewer*, raw source A / active Output B, independent Fit/100% + pan over the checkerboard,
  channel views `RGB/R/G/B/A/Luma`, the pixel readout with the Rec.709 luma formula
  `0.2126·R + 0.7152·G + 0.0722·B` at full float precision, and the explicit statement that inspecting never runs
  a second evaluation); the multi-selection, mute, copy/paste and Save Selection as Effect rules (an extractable
  selection needs exactly one incoming and one outgoing boundary link). A new **Shortcuts** section lists the
  actual bindings: the canvas keys apply only while the canvas has focus, and there are deliberately
  no window-level copy/paste/mute shortcuts — text editors keep their own keys — and the standard menu
  accelerators follow the platform mapping (`⌘` on macOS) while the explicit bindings use the Control key (`⌃`). Two new
  pinned docs tests in `tests/test_compositor_docs.py` cover the tokens and this log (replacing the WP6-era
  "deferred to WP7-8" assertion); the suite teardown leak guard asserts every window leaves no timers or worker
  threads behind.

### Verification (WP7-9)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_inspect.py tests/test_compositor_editor.py \
    tests/test_compositor_window.py tests/test_compositor_effects.py   # 238 passed, 1 skipped
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py tests/test_compositor_editor.py
# 750 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP7 is complete; WP8-1 (consolidate verification fixtures and the no-thread/no-timer guard) is next.

## Compositor WP8 — verification, documentation and migration notes (WP8 complete)

* **WP8-1 — consolidate verification fixtures and the no-thread/no-timer guard** (impl `81bc43e`) —
  `assert_compositor_clean` now also rejects a window whose `_worker_pool` is the global `QThreadPool` (the
  window owns a private pool). The single `time.sleep` left in the compositor verification set
  (`test_render_control_tracks_pauses`) is gone: the test monkeypatches a fake clock onto
  `fractalchemy.render.control`, so pause tracking is exact with no wall-clock wait. Every bare
  `wait_for_evaluation()` call (176 sites across the window/async/inspect/editor suites) now passes the
  explicit positive timeout `5.0`. Two guard self-tests in `tests/test_compositor_async.py` prove the
  `compositor_leak_guard` catches a live debounce timer and an active pool thread (and passes the clean
  window again, with `_cleanup_evaluation()` idempotent when called twice); the parented-hide and
  top-level-close paths stay pinned by `test_hide_parented_window_cleans_timers_workers_cache` and every
  fixture teardown. Four audit tests in `tests/test_compositor_docs.py` pin the fixture rules: offscreen
  setup lives only in conftest before the first import with no duplicate `qapp` fixtures, no
  sleeps/qWait/`_evaluate_now`/`_timer.stop(); _evaluate()` helpers/benchmark harnesses anywhere in the
  suites (and no `benchmarks/` directory), every marker used is registered in `pytest.ini` with the exact
  offscreen command documented in `docs/compositor.md`, and the WP5 call-count evidence tests carry no
  wall-clock timing. The docs gain a **Verification** section with that exact command.

### Verification (WP8-1)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py -k "offscreen or deterministic or markers or evidence"   # 4 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_async.py -k "leak_guard_self or guard_fixture"                    # 2 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_final_render.py::test_render_control_tracks_pauses                            # 1 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_compositor_domain.py tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_async.py \
    tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py \
    tests/test_compositor_docs.py tests/test_final_render.py
# 756 passed, 6 skipped — the suite teardown leak guard (thread/timer checks) passes for every window
.venv/bin/ruff check .    # All checks passed!
```

WP8-1 is complete; WP8-2 (final README and `docs/compositor.md` consistency pass) is next.

* **WP8-2 — final README and `docs/compositor.md` consistency pass** (impl `5dcfe6f`) —
  `docs/compositor.md` gains an overview sentence naming the headline features (asynchronous evaluation, effects,
  mute, inspect viewer), a **Known limitations** section (no draft proxy preview, cooperative per-node/per-input
  cancellation granularity that never interrupts C/SciPy calls, one-in/one-out effect boundaries, the protected
  Input/Output limits, per-graph non-persisted undo) and the recipe bullet now names the PNG tEXt keyword `flame`
  (`render/png_tiff.PARAMETERS_KEY`). The README compositor section gains an *Async, effects, mute and inspect*
  bullet (linear EXR, inspect viewer, effects, mute, asynchronous evaluation) and the required relative link to
  `docs/compositor.md`. Four pinned tests in `tests/test_compositor_docs.py`: the docs coverage matrix
  (overview tokens, node/pipeline coverage, the four exact storage keys, the format matrix and recipe-only list,
  the limitations, shortcuts and the offscreen command, plus the four stale-claim negatives); the README section
  (link target exists, the six feature tokens, no stale claims); a real markdown link/anchor checker for both
  files (GitHub-style slugs, fenced code skipped, external links ignored — no broken links found); and a
  symbols/keys cross-check against the code constants (`io.GRAPHS_KEY`, `io.PRESETS_KEY`,
  `io.DISPLAY_TRANSFORM_KEY`, `window.GEOMETRY_KEY`, `png_tiff.PARAMETERS_KEY`, the clipboard MIME/prefix, the
  effect format/version and both graph metadata keys).

### Verification (WP8-2)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py    # 22 passed
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py \
    tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py \
    tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py \
    tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py \
    tests/test_compositor_inspect.py tests/test_compositor_editor.py
# 760 passed, 6 skipped
.venv/bin/ruff check .    # All checks passed!
```


* **WP8-3 — migration/appearance notes and the consolidated pinned-test update ledger** (impl `79d8507`) —
  `docs/compositor.md` now carries the consolidated **Migration and intentional appearance changes** section
  covering (a)–(h) with exact values: alpha-correct filters/resampling/compositing, six-mode Porter-Duff and 15
  blend modes, premultiplied RGBA morphology (intentional colour change), hidden RGB, `1e-8` epsilon and unchanged
  opaque outputs; colour `#808080` → linear `≈0.2159`/`≈0.216`/`≈0.2158605` with white/black unchanged and
  `color_space` explicit; scene-linear HDR EXR with associated alpha, depth 16 = half / float16, all other depths
  float32, dialog default 32, explicit 16-bit preserved, Standard sRGB registry for preview and LDR save; Time
  `frame` key retained as offset default 0 emitting `context.frame + offset`, Frame control default 0 session state;
  source switch keeps graph and clears undo/redo; Read Image relative paths resolve the source directory, stored
  unchanged, missing files diagnostic; schema version 3 tolerant vs strict readers, preserved `compositor/graphs`,
  `compositor/presets`, `compositor/display_transform` and `compositor/geometry` keys, render-window handoffs,
  `.fcomp.json` / `.fxe.json` / embedded PNG/EXR/SVG matrix, recipe-only formats and no proxy path; and unchanged
  renderer `save_image`, `SaveOptions()` defaults, `OutputPanel` 16-bit display-referred default and dialogs.
  The section includes the **pinned-test update ledger** table with every §1.5 entry, its owning task and final
  assertion; README links the migration anchor. Four pinned tests in `tests/test_compositor_docs.py`: section
  coverage with exact tokens/values and stale-opposite-claim negatives; source audit of every pinned ledger test
  and location (unchanged sRGB numbers, source-switch history cleared, Read Image diagnostic, schema v3, six-arg
  save lambdas, EXR/PNG linear assertions, switch validation/lazy call counts, removed wait helper, Time offset);
  collection-time `pytest --collect-only` audit of the hard-coded WP1–WP7 required test names plus pinned tests
  (original source-switch and Read Image names retained, no removed wait-helper node); and a TASK_STATE audit.
  Cross-check: D1–D8 decisions and WP1–WP7 exit evidence are recorded in TASK_STATE/plans, no proxy path is
  documented, docs values/thresholds are exact, and no stale opposite claims remain.

### Verification (WP8-3)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py -k "wp8_migration or wp8_pinned or wp8_tests or wp8_task"
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py
# 26 passed (docs); 764 passed, 6 skipped (canonical compositor suite)
.venv/bin/ruff check .    # All checks passed!
```


WP8-3 is complete; WP8-4 (update `TASK_STATE.md` and mark the original plan historical) is next.

* **WP8-4 — update `TASK_STATE.md` and mark the original plan historical** (impl `3694c36`) —
  `TASK_STATE.md` now records the final compositor programme status in the repo itself: all work packages
  WP1–WP8 are complete and verified on branch `compositor`, with links into `docs/compositor.md` (the window /
  async + inspect, migration and intentional appearance changes, pinned-test update ledger, known limitations and
  verification), the exact offscreen test commands/results, and the notable decisions/deviations/feasibility
  follow-ups (no proxy path, built-in effect JSON packaging without a manifest, vector/scalar classifications, and
  the source-plan path prefix difference plus the clipboard MIME/text prefix). The repo-versioned note marks the
  original `Fractalchemy Compositor — Correctness, Performance, and Workflow Plan`
  (`/home/stan/.opencode/plan/compositor-improvements-plan.md`) as historical/implemented, states that the marker
  is recorded in `TASK_STATE.md` and `plans/compositor-improvements-plan.md` so it does not require an
  uncommitted external markdown file, and references the repo copy `plans/compositor-improvements-plan.md`.
  Four pinned tests in `tests/test_compositor_docs.py`: final programme status/links/evidence/exception-token
  audit, always-run repo historical-note assertion, conditional external-plan status check (only status line
  contains `historical` and `implemented` while all section/D1–D8/WP1–WP8 headings remain; skipped because the
  external file is absent), and an always-run check that no uncommitted external file is required.

### Verification (WP8-4)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py -k "final_compositor or historical_plan or external_plan or uncommitted_external"
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py
# 30 collected: 4 passed in the targeted run (external-plan test skipped when absent), docs suite result below
```

WP8-4 is complete; WP8-5 (final exit-criteria, code-quality, and regression audit) is next.

* **WP8-5 — final exit-criteria, code-quality, and regression audit** (impl `ade89b4`) —
  `fractalchemy/compositor/__init__.py` now imports and lists the remaining pinned §1.3 public symbols
  (`GRAPH_FORMAT`, `GRAPH_FORMAT_VERSION`, `export_graph`, `import_graph`, `read_embedded_graph`). Three pinned
  audit tests in `tests/test_compositor_docs.py`: static correctness audit (shared `decode_colour_param` ownership,
  no local transfer definitions in `nodes.py`/`evaluate.py`, renderer-local EXR transfer unchanged, no implicit
  resampling in `to_image`/`process_node`/viewer image, single `EvaluationDiagnostic`, zero debug leftovers,
  no duplicate colour/alpha/evaluate helpers, every pinned package symbol exported with submodule identity);
  final exit-criteria/evidence checklist (D1–D8 and WP1–WP8 with docs controls/storage keys/formats/limitations,
  writer/renderer unchanged evidence, cache/generation/no-second-evaluation evidence and exact canonical command);
  writer/format regression audit (`SaveOptions` defaults, `save_image` signature, renderer defaults via
  `FinalRenderSettings`/`OutputPanel` EXR default 16, and unchanged `tests/test_final_render.py` regressions).
  `tests/test_compositor_window.py` gains `test_end_to_end_compositor_smoke_workflow_offscreen`: open 64×48
  mid-grey source, exposure gain 2 + Time→Colour Ramp branch at frame 3, inspect viewer action A/B raw composite
  checks, display-transform switch canvas/save change with zero new jobs, canvas `M` mute/unmute one undo per
  change, Ctrl+C/Ctrl+V copy/paste fresh ids and one undo, Save Selection as Effect + Import Effect UI on another
  wire one undo, `.fcomp.json` export/reset/import round-trip, recover embedded graph from saved PNG, EXR depth 32
  linear + PNG depth 16 LDR with recipe/display checks, graph validation, no modal stalls, clean leak guard and
  clipboard restoration. Full WP8-5 exit-criteria checklist is recorded in the final WP8-5 section below.

### Verification (WP8-5)
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_docs.py -k "exit_correctness or all_exit_criteria or final_exit_verification"
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor_window.py::test_end_to_end_compositor_smoke_workflow_offscreen
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py
Result: 771 passed, 7 skipped
.venv/bin/ruff check .    # All checks passed!
```

WP8-4 is complete; WP8-5 (final exit-criteria, code-quality, and regression audit) is complete (impl `ade89b4`).

## Compositor programme — final status (WP8-5)

All work packages **WP1–WP8 are completed and verified** on branch `compositor`: 59/59 tasks (WP1-1–WP1-6,
WP2-1–WP2-8, WP3-1–WP3-8, WP4-1–WP4-8, WP5-1–WP5-7, WP6-1–WP6-8, WP7-1–WP7-9, WP8-1–WP8-5) are recorded in
`plans/compositor-tasks.md` and logged per task above. The Qt-free `fractalchemy/compositor/` core, the thin
`fractalchemy/ui/compositor/` layer, the shared image writer/theme and the untouched renderer path match the
original approved decisions D1–D8.

**Documentation links**
- [The window](docs/compositor.md#the-window) — controls, async worker/cache, display transform, muted nodes and inspect viewer.
- [Migration and intentional appearance changes](docs/compositor.md#migration-and-intentional-appearance-changes) —
  alpha, colour, EXR/display, Time/frame, source switch, Read Image, schema/files and unchanged renderer notes.
- [Pinned-test update ledger](docs/compositor.md#pinned-test-update-ledger) — every §1.5 pinned test, owning task and
  final assertion.
- [Known limitations](docs/compositor.md#known-limitations) and [Verification](docs/compositor.md#verification).
- Per-task evidence and commands are in this file and `plans/compositor-tasks.md`; `README.md` links the docs.

**Exact offscreen test commands / results summary**
```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py
Result: 771 passed, 7 skipped (WP8-5 final run)
.venv/bin/ruff check .    # All checks passed!
```
The docs-pinned command `QT_QPA_PLATFORM=offscreen pytest -q tests/test_compositor.py tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_compositor_domain.py tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py tests/test_compositor_docs.py tests/test_final_render.py` is the same suite (order differs only). Every compositor window test runs under the teardown leak guard (no timers or worker threads left); `tests/test_final_render.py` writer/renderer regressions pass unchanged.

**Notable decisions, deviations and feasibility follow-ups**
- **No proxy path:** evaluation and saves always use the full-resolution linear composite; draft proxy preview
  scaling stays deferred (documented in Known limitations). Cache bounds, generation cancellation, and zero extra
  evaluations for inspect/display interactions are pinned by WP5/WP7 tests.
- **Built-ins packaging choice:** built-in effects are four JSON files under
  `fractalchemy/compositor/builtin_effects/` loaded with `importlib.resources.files("fractalchemy.compositor")`;
  no packaging manifest was added or assumed. Follow-up: add packaging metadata only if a manifest is introduced.
- **Vector/scalar classifications:** vector and scalar sockets stay distinct typed values; scalar utilities and
  pure data nodes are classified in the `raw` alpha family because they carry no image alpha semantics, while
  image-bearing nodes cover the audited spatial/composite/explicit/pointwise families. `to_scalar` / `to_vector`
  broadcast constants and keep spatial shapes unless explicit `fit=True`.
- **Prefix differences:** the clipboard MIME `application/x-fractalchemy-compositor-nodes+json` and plain-text
  prefix `FRACTALCHEMY_COMPOSITOR_NODES:v1
` match the pinned contract exactly; the source-plan path prefix
  `/home/stan/.opencode/plan/` differs from the repo copy `plans/compositor-improvements-plan.md`, which is the
  versioned record.
- **Other feasibility follow-ups:** cancellation is cooperative before each node/input (never interrupting C/SciPy
  calls), effect boundaries are one image in / one image out, Input/Output stay protected, per-graph undo is not
  persisted, and renderer callers were left untouched.

**Historical plan reference:** the original
`Fractalchemy Compositor — Correctness, Performance, and Workflow Plan`
(`/home/stan/.opencode/plan/compositor-improvements-plan.md`) is **historical / implemented**; the historical
marker is recorded in repo-versioned `TASK_STATE.md` and `plans/compositor-improvements-plan.md`, so it does not
require an uncommitted external markdown file and that path does not have to be committed or present. Pinned-test
ledger and verification evidence are recorded above and in `docs/compositor.md`.

## Compositor WP8-5 — final exit-criteria, code-quality and regression audit

Final audit: every decision D1–D8 and every work-package exit WP1–WP8 is verified against implemented code and tests; the 59/59 tasks are completed on branch `compositor`. This audit also exported the remaining pinned public symbols (`GRAPH_FORMAT`, `GRAPH_FORMAT_VERSION`, `export_graph`, `import_graph`, `read_embedded_graph`) from `fractalchemy.compositor` and added the static/code-quality audit, final-criteria evidence, writer-regression and end-to-end offscreen smoke tests. No unresolved blockers: none.

### Exit evidence by decision and work package

- **D1 / WP2 — straight-alpha alpha contract:** linear straight-alpha float32 images; shared `premultiply`/`unpremultiply` helpers with the `1e-8` `safe_alpha` guard; spatial filters and resampling run premultiplied and return straight RGB; morphology acts on premultiplied RGBA; W3C blend equations and explicit Porter-Duff modes; alpha clamped only at display/save edges. Evidence: `tests/test_compositor_alpha.py` and `tests/test_compositor.py`.
- **D2 / WP3 — arrays own their dimensions:** `inherit`, `generator`, `explicit`, `combine` and data domain policies; `resolve_domain`/`required_inputs`; `to_image` keeps its own shape unless `fit=True`; no implicit coercion in `process_node` or viewer output; generators use the reference domain and combine policies resample only declared auxiliary inputs. Evidence: `tests/test_compositor_domain.py`, `tests/test_compositor_typed.py` and the static audit in `tests/test_compositor_docs.py`.
- **D3 / WP1 — scene-linear save and display transform separate:** `save_linear_image` writes linear HDR scene-linear EXR (float32 by default, `16` = half, explicit 16 preserved), while LDR formats go through the shared display-transform registry; compositor dialog default is 32 while the renderer dialog default stays 16. Evidence: `tests/test_compositor_colour.py`, `tests/test_compositor_window.py::test_compositor_save_dialog_defaults_exr_to_32_and_preserves_explicit_16` and `tests/test_final_render.py`.
- **D4 / WP4 — linear colour parameters and honest sources/frames:** colour parameters are display-coded hex and linearised once through `decode_colour_param` (`#808080` → linear ≈ `0.2158605`); consumers use shared helpers with no duplicate transfer definitions; Read Image resolves relative paths and reports diagnostics; Time adds the evaluation `frame` offset; source switch clears undo/redo history; the Frame control and migration notes are documented. Evidence: `tests/test_compositor_colour.py`, `tests/test_compositor_typed.py`, `tests/test_compositor_window.py` and `tests/test_compositor_docs.py`.
- **D5 / WP5 — snapshot evaluation with explicit result state:** snapshot job with generation tokens and cancellation, per-node cache with byte bound/FIFO-LRU invalidation fingerprints, lazy parameter-aware Switch evaluation, `mute` bypass semantics/persistence, window-owned async worker pool and session cache lifecycle; no proxy path. Evidence: `tests/test_compositor_async.py` including `test_cache_put_get_lru_byte_bound_and_copy_isolation` (cache byte bound), `test_generation_advance_sets_cancel_and_cancelled_job_does_not_apply` (generation cancellation) and `tests/test_compositor_docs.py`.
- **D6 / WP6 — portable graphs, effects and embedded schema:** schema v3 tolerant readers and strict `parse_graph_strict`; `.fcomp.json` export/import; built-in packaged effects and `.fxe.json` load/save with strict validation; embedded machine-readable graph JSON in PNG, EXR and SVG and explicit recover-graph UI; one-step document undo for export/import and effects. Evidence: `tests/test_compositor_io.py`, `tests/test_compositor_effects.py`, `tests/test_compositor_window.py` and `tests/test_compositor_docs.py`.
- **D7 / WP7 — inspect viewer separate from the canvas:** A/B inspect viewer shows raw source/active output with linear/display pixel readout, channels, fit/100%, pan and cached conversions; display-transform changes re-convert stored arrays without a second evaluation (never trigger evaluation); canvas multi-selection with one-step batch drag/delete, keyboard shortcuts, mute/bypass UI, copy/paste with internal links and Save Selection as Effect have editor tests; inspect/display interactions never change the job count, with no second evaluation for inspect or display changes. Evidence: `tests/test_compositor_inspect.py` (`test_inspect_interactions_never_evaluate_start_timers_or_edit_graph`, `test_transform_change_updates_open_inspect_viewer_no_eval`), `tests/test_compositor_editor.py` and `tests/test_compositor_window.py`.
- **D8 / WP8 — honest sources, frames, verification and documentation:** all WP1–WP8 exits and D1–D8 decisions audited; no debug leftovers or duplicate colour/coercion helpers; `fractalchemy.compositor` exports every pinned §1.3 public symbol; docs match implemented controls, shortcuts, storage keys (`compositor/graphs`, `compositor/presets`, `compositor/display_transform`, `compositor/geometry`), formats, metadata and known limitations; migration and pinned-test ledger recorded; final offscreen smoke covers open→edit→frame→inspect→display→mute/paste→effect→export/import→recover→EXR/LDR save. Evidence: `tests/test_compositor_docs.py` (audit helpers, exit checklist, writer regressions), `tests/test_compositor_window.py::test_end_to_end_compositor_smoke_workflow_offscreen` and the suites below.
- **Docs audit:** `docs/compositor.md` and `README.md` document the window controls, `### Shortcuts`, async/cache/switch/mute, no proxy path (no draft proxy preview), linear EXR, the display-transform registry, the alpha contract, domains, colour/frame/source switch, schema v3, `.fcomp.json`/`.fxe.json`, embedded metadata (`fractalchemy_graph`, `fractalchemy:graph`, `<!--fractalchemy_graph`), recipe-only TIFF/JPEG/WebP/AVIF/HEIF/JXL/BMP, inspect viewer and inspect/editor conveniences, known limitations (cancellation granularity, one-in/one-out effects, protected nodes) and verification. No stale EXR rendering claims remain.

### Writer/renderer and regression evidence

- The shared writer/renderer normal path is unchanged: `render/output.py::save_image` signature stays `[image, path, fmt, options]`, `SaveOptions()` defaults stay `depth 8`, `transparent False`, `quality 95`, `lossless False`, `parameters ""`, `attributes {}`, `parameters_key "flame"`, `graph_json ""`; renderer callers were left untouched.
- Writer/format regressions pass unchanged: `tests/test_final_render.py::test_exr_is_linear_premultiplied_and_carries_metadata`, `tests/test_final_render.py::test_every_available_format_writes_and_png16_is_exact` and `tests/test_final_render.py::test_save_image_defaults_and_exr_behaviour_unchanged`; renderer output panel EXR default remains 16.
- Cache bounds, generation cancellation and inspect/display no-second-evaluation checks are pinned by `tests/test_compositor_async.py::test_cache_put_get_lru_byte_bound_and_copy_isolation`, `tests/test_compositor_async.py::test_generation_advance_sets_cancel_and_cancelled_job_does_not_apply`, `tests/test_compositor_inspect.py::test_inspect_interactions_never_evaluate_start_timers_or_edit_graph` and `tests/test_compositor_inspect.py::test_transform_change_updates_open_inspect_viewer_no_eval`.
- Window tests run under the deterministic leak guard fixture (no active timers, no running worker threads, no global thread pool); `test_end_to_end_compositor_smoke_workflow_offscreen` also asserts the graph validates, no modal dialog stalls, the clipboard is restored and inspect/display interactions leave the job count unchanged.

### Final verification command and result

```
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_compositor.py tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_final_render.py tests/test_compositor_docs.py tests/test_compositor_domain.py tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py
Result: 771 passed, 7 skipped
.venv/bin/ruff check .    # All checks passed!
```

The command runs every compositor module (`tests/test_compositor.py`, `tests/test_compositor_alpha.py`, `tests/test_compositor_colour.py`, `tests/test_compositor_typed.py`, `tests/test_compositor_window.py`, `tests/test_compositor_docs.py`, `tests/test_compositor_domain.py`, `tests/test_compositor_async.py`, `tests/test_compositor_io.py`, `tests/test_compositor_effects.py`, `tests/test_compositor_inspect.py`, `tests/test_compositor_editor.py`) plus `tests/test_final_render.py` writer/render regressions. No unresolved blockers; all 59/59 compositor tasks are complete and verified.

