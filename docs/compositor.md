# The Compositor

The Compositor grades a rendered image with a Blender-style node graph. It is a non-modal tool window of the main
window (*Windows ▸ Compositor*, `Ctrl+Alt+1`, the toolbar button), and every render window has a **Compositor** button
that opens the file its last finished render wrote. It never re-runs a render and never touches the fractal: it only
reads an image from disk, grades it in linear light, and writes a new composite. Evaluation is **asynchronous** on a
window-owned worker pool, **effects** apply as reusable one-wire splices (built-ins or `.fxe.json` files), nodes can
be **muted** or bypassed, and the **inspect viewer** gives a pixel-accurate A/B readout — the sections below list
every control, and *Known limitations* collects the deferred items.

## The window

```
┌ Add ▾  Preset ▾ │ Frame [0] │ Add Viewer │ Undo  Redo │ Refresh  Save  Save As… │ Close ─────┐
│                                                                               │
│   [Input] ─────► [Exposure] ─────► [Output: the composite]                     │  Source / Composite facts
│        └──────► [Blur] ──────────► [Output 2: another view]                    │  Properties (selected node)
│                                                                               │
└───────────────────────────────────────────────────────────────────────────────┘
```

* **Input** — one per graph, not deletable. Shows the source path and a *Browse…* picker (any format the renderer can
  write, EXR included). Changing it keeps the current node setup (the graph is not reset) and stores that setup under
  the new path; the first open of a path restores the graph stored for it, or a fresh one.
* **Processing nodes** — 142 kinds in the add menu, grouped as Source, Colour, Filter, Transform, Channels,
  Composite, Mask and Utility (grading, blur / sharpen / glow, transforms and corner pin, channel shuffle and
  separate / combine, keys and mattes, Mix / Merge with fifteen blend modes, ramps / checker / noise / shape
  generators, Read Image). The first five parameters are sliders inside the node; hold `Ctrl` while dragging a
  slider for ten times finer movement. Click a value to type an exact number (Enter or clicking away commits, Esc
  cancels; it is clamped to the parameter's range). Every other parameter — enums, booleans, colours, file paths,
  text, and any slider the frame cannot fit — is edited in the **Properties** panel; each edit is one undo step.
* **Typed sockets** — every input and output declares a `SocketType`: image, mask, scalar, depth, vector or colour.
  Inputs stack down the left edge, outputs down the right, each painted in its type's colour. A wire may widen
  safely (image → mask / scalar / depth / vector, scalar / mask → image, …) but nothing collapses into a colour, and
  only an image, another vector or a colour can become a vector — a scalar, matte or depth plane cannot; an
  incompatible drop is refused with a status message. Nodes with one port
  per side keep the socket centred, so simple graphs look exactly as before.
* **Output** — one or more per graph. *Add Viewer* adds another Output (connected to the selected node when it has
  an image output); the last remaining one cannot be deleted. Every Output is evaluated in one pass and draws its
  own composite at its actual dimensions, scaled only to fit its cell; the selected Output is the **active viewer**,
  whose actual `W × H` the facts panel and status bar report and whose raw composite *Save* writes. Different
  Outputs may legitimately have different dimensions. An unwired Output shows nothing.
* **Adding** — `Shift+A`, *Add ▾*, double-click empty canvas and right-click → *Add node…* all open the same
  searchable popup at the pointer. With an empty query it is grouped under its categories in a Blender-style order
  (Source, Colour, Filter, Transform, Channels, Mask, Composite, Utility), alphabetical inside each group; the bold
  headings cannot be chosen and ↑ / ↓ step over them. Typing switches to one ranked list — a title, a parameter
  label (`gain` finds Exposure), a keyword or a category — ↑ / ↓ choose, Enter adds, Esc cancels. The new node lands
  where the popup was opened.
* **Presets** — *Preset ▾ → Save Preset…* names the current node setup; the menu then lists every saved setup, and
  choosing one replaces the graph in one undo step. *Delete Preset…* removes one. Presets are independent of the
  source image, so the same look can be reused across renders.
* **Graph files** — *Graph ▸ Export Graph…* writes the current graph as a `.fcomp.json` file (the extension is
  appended when missing); *Graph ▸ Import Graph…* replaces the graph from such a file in one undo step, keeps it
  persisted under the current source path and re-evaluates. Import strictly validates the file before touching the
  graph; errors show one warning and leave the graph, history, selection, settings and evaluation unchanged.
  *Graph ▸ Recover Graph from Image…* replaces the graph with the machine-readable JSON embedded in a PNG / EXR /
  SVG (open-filter `Compositor images (*.png *.exr *.svg)`), in one undo step, persisted and re-evaluated, with
  status starting `Recovered`. Recovery is explicit-only — opening an image never reads embedded graphs or
  auto-recovers — and unsupported formats, absent metadata, recipe-only files and malformed graphs warn once with
  the reason and change nothing; recipe metadata is never parsed as a graph.
* **Effects** — *Effects ▾* lists the built-in effects (Black & White, Crisp Detail, Soft Bloom, Warm Film Grade, in
  package file-name order) followed by *Import Effect…*. Clicking a wire selects it; node selection clears the wire
  selection. Effect actions are enabled only while a wire is selected, and the canvas right-click menu offers the
  same built-ins and *Import Effect…* under its *Effects* submenu (alongside the existing node/link actions).
  Applying a built-in or an imported `.fxe.json` (open-filter `Effect files (*.fxe.json)`) strictly validates the
  fragment and the selected Image link before mutating anything, splices the cloned nodes with fresh ids into that
  wire as one undo step, selects the inserted nodes with the last as primary, persists and re-evaluates, and reports
  status starting `Applied`. Invalid or incompatible effects warn once with the reason and leave the graph, undo
  history, selection, saved settings and evaluation unchanged; an import-dialog cancel is silent.
 * **Save Selection as Effect** — *Graph ▾* carries *Save Selection as Effect…* (no keyboard shortcut; the node
   right-click menu offers the same entry), enabled whenever something is selected. It extracts the selected
   non-protected nodes and the links between them into a validated `.fxe.json` fragment bounded by virtual
   Input/Output nodes, then — after a name prompt (trimmed; a cancel or whitespace is a silent no-op) and a
   save-path prompt (the extension is appended when absent) — writes only that file. The graph, selection, undo
   history and evaluation never change; an extractable selection needs exactly one incoming and one outgoing
   boundary link, and the window warns once with the reason before any dialog opens — mutating nothing — for
   protected nodes, zero or multiple boundary links or disconnected selections; a save-path cancel is silent.
* **Wiring** — drag from an output socket to an input socket to wire or rewire; drop on a node body and the first
  free compatible input takes the wire. Drag an unwired, single-image-in/out node onto a wire to splice it in
  (`source → node → target`, one undo step; the wire highlights while the drop is valid). A node with several ports
  is added beside the wire instead. Right-click a node / link to duplicate or delete; Del / Backspace deletes the
  selection.
 * **Multi-selection** — plain click selects one node; `Ctrl`+click appends a node or removes it when it is already
   selected (the primary then becomes the last remaining id in order, or nothing); `Shift`+click appends a non-member
   or promotes an existing member to the end; a plain click on a selected member promotes it to primary and keeps the
   rest. The primary is always the last of `selected_ids` and drives the properties panel and the active Output.
   Dragging moves every selected node by the same world delta as one undo step (the batch applies on release);
   Del / Backspace deletes the whole selection as one undo step, skipping the protected nodes (the Input and the
   last Output) with a status remark naming them; duplicate copies only the primary node. After undo / redo / graph
   replacement the selection prunes itself to the ids that still exist (primary last or none) with at most one
   `selection_changed` emission.
 * **Mute / bypass** — *Edit ▸ Mute* (the action text flips to *Unmute* when every eligible selected node is
   already muted), `M` with the canvas focused, or the node's right-click menu mute the eligible selected nodes as
   one undo step (`CompositorDocument.set_muted_many`); the selection itself never changes. A muted spliceable node
   bypasses inline — its input passes through untouched and no diagnostic is emitted — while muting a generator or
   another non-spliceable node emits the WP5-4 warning diagnostic and substitutes typed safe defaults (only when the
   node is reachable from an Output, since evaluation is lazy). The Input and Output nodes cannot be muted: they are
   skipped with a status remark naming them, and the action disables when nothing eligible is selected. Muting is
   part of the graph (persisted and undoable); the canvas paints muted nodes dimmed and `painter_state(node_id)`
   reports `selected / muted / dimmed / collapsed`.
 * **Copy / paste** — `Ctrl`+`C` / `Ctrl`+`V` with the canvas focused (no window-level shortcuts, so editors keep
   their own keys) copy the selected non-protected nodes — plus only the links between them — to the system
   clipboard as the MIME type `application/x-fractalchemy-compositor-nodes+json` and as `FRACTALCHEMY_COMPOSITOR_NODES:v1`-prefixed
   canonical JSON (`compositor/clipboard.py`), reporting skipped protected nodes. Paste reads the MIME bytes (or the
   prefixed text), strictly revalidates the payload (unknown kinds, protected nodes, bad parameters, dangling,
   self-feeding, duplicate or cyclic links are all refused with a status remark and no mutation), pastes through
   `CompositorDocument.paste_nodes` as one undo step with fresh ids and deep-copied parameters, selects the pasted
   nodes and steps every repeated paste a further 32 px (the counter resets on each copy). The node context menu
   offers the same Copy / Paste actions.
* **Cutting** — `Ctrl`+right-drag draws a dashed stroke and cuts every wire it crosses (one undo step); a plain
  right-click still opens the context menu, and Esc cancels a cut. An unwired Output shows nothing.
* **Collapsing** — double-click a node's title, click the chevron in its header's top right (or use *Collapse Node*
  in its context menu) to shrink it to a title bar with its sockets still attached; the same gesture expands it. Wires follow the compact frame, parameter hit
  areas disappear while it is folded, and the collapsed state is a view setting (it is not stored in the graph or in
  the undo history).
 * **Inspect Viewer** — *View ▸ Inspect Viewer* (a checkable action) opens a floating, non-modal dialog holding the
   dedicated `InspectViewer`: side **A** is the raw loaded source image, side **B** the active Output's raw
   composite, each fitted independently (Fit or 100%, with pan) over the fixed checkerboard. Channel views
   `RGB/R/G/B/A/Luma` and the pixel readout (`pixel_readout` / `readout_text`) report the pixel under the cursor:
   unclipped linear RGBA at full float precision (never clipped or quantised), display-transformed RGBA through
   the selected display transform, and the Rec.709 luma `0.2126·R + 0.7152·G + 0.0722·B` of the linear values,
   passed through that transform as grey (not Rec.709 of the display RGB). Everything routes from the stored raw
   arrays — source load/clear, active-Output change, transform change, applied result, undo/redo, graph
   import/recover and reset — and never runs a second evaluation, starts a timer, edits the graph or writes
   settings; hiding the dialog or closing/hiding the compositor cleans the dialog up with no orphan window.

The canvas is a painted `QWidget` with explicit mouse handling (the same idiom as the timeline and triangle views),
backed by a pure-Python model — pan by dragging empty canvas, zoom with the wheel about the cursor.

### Shortcuts

The canvas keys apply only while the canvas has focus (a text field keeps its own keys), and there are deliberately
no window-level copy/paste/mute shortcuts:

| Keys | Action |
| --- | --- |
| `Shift`+`A` | Add node popup |
| `Ctrl`+`Z` / `Ctrl`+`Shift`+`Z` | Undo / redo (window action and canvas) |
| `Ctrl`+`R` | Refresh (re-evaluate) |
| `Ctrl`+`S` / `Ctrl`+`Shift`+`S` | Save / Save As… |
| `Delete` / `Backspace` | Delete the selected nodes (one undo step) |
| `M` | Mute / unmute the eligible selected nodes |
| `Ctrl`+`D` | Duplicate the primary selected node |
| `Ctrl`+`C` / `Ctrl`+`V` | Copy / paste the selected nodes |
| `Esc` | Cancel an in-progress cut or wire drag |
| `Ctrl`+right-drag | Cut every wire the stroke crosses |

`Ctrl`+click / `Shift`+click extend the selection, a plain click on empty canvas clears it, the wheel zooms about
the cursor and dragging empty canvas pans. Shortcuts are written as literal `Ctrl` sequences; on macOS the standard
menu accelerators (Undo `⌘Z`, Save `⌘S`, Save As… `⌘⇧S`) display with `⌘`, while the explicit bindings above use
the Control key (`⌃`).

### Undo

The in-memory undo history is per graph and is a stack of graph snapshots. A **gesture** is one step: a slider sweep or
a node drag (including a splice on release) is merged until the mouse is released (`begin_gesture` / `end_gesture` in the
document); a menu action or a discrete edit is one step, and so are inserting a new node between two nodes, cutting
several wires with one stroke, typing a value into a node, a multi-node batch move or batch delete (`move_nodes` /
`remove_nodes`), and loading a preset. No-op edits record nothing. Undo
history is never persisted. Switching the source image keeps the node setup but clears the history (a fresh edit
session on the new path; `set_source_path` notifies once so the Undo / Redo actions refresh, and a switch during an
open gesture closes it safely); switching to the same path is a no-op that keeps the history (WP4-6).

## The data model

Every value in the pipeline is a **linear, straight-alpha `(H, W, 4)` float32 image**. Conversions happen only at the
edges:

| Edge | Conversion |
|---|---|
| Load an LDR file | display sRGB → linear (inverse sRGB curve); straight alpha kept |
| Load an EXR | already linear; `fractalchemy:colorspace` / `fractalchemy:alpha` are the authority; associated alpha is unpremultiplied |
| Display | linear → display through the display-transform registry (`colour.py`, initial `"srgb"` / *Standard sRGB*), quantised to 8-bit for the viewer only |
| Save EXR | scene-linear float via `save_linear_image` (32-bit float by default, explicit 16-bit half), associated alpha when transparent; HDR preserved |
| Save LDR | linear → display uint16 through the display-transform registry, then the renderer's shared `save_image` writer |
| Colour parameters | stored and displayed as display-coded `#rrggbb` / `#rrggbbaa` sRGB hex; decoded once to linear at consumption through the shared sRGB EOTF (`colour.decode_colour_param`, RGB linearised, alpha untouched) |

Colour parameters keep their human-readable hex storage and editor round-trip. Every colour-consuming processor
decodes the hex once with the shared sRGB transfer function, so `#808080` becomes linear RGB `≈0.2159`
(about `0.216`; exactly `≈0.2158605`; `#000000` stays 0 and `#ffffff` stays 1; `#rrggbbaa` alpha is preserved by
the colour node). Existing graphs therefore intentionally render darker for display-coded mid-tones; white and
black endpoints are unchanged.
Colour socket values already carry linear RGBA components and `to_colour` returns them without another transfer
(`colour_value` / `to_colour` are not decoded a second time). `color_space` remains an explicit `sRGB → linear` /
`Linear → sRGB` image conversion using the same shared helpers — it is never inserted automatically and is not
double-applied to colour parameters.

The graph itself (`CompositorGraph`) is plain Python: nodes with positions and parameters, **typed** links carrying a
source socket and a target socket key, validation (exactly one Input, at least one Output, every required input
wired — `required_inputs(kind, params)` maps `switch` / `switch_data` to only their clamped selected socket — no
dangling links, no cycles — a cycle is refused at `connect` time), and a topological order for evaluation.
Evaluation is **pull-based and memoised per node**, explicitly **not per socket**: each node's outputs are computed
once per pass, however many wires read them, and a split node therefore feeds two branches from one evaluation.
Switch nodes are **lazy**: `required_inputs(kind, params)` requires only the clamped selected `input{index}` socket
during validation and evaluation, so wired unselected Switch sockets are not required and stay idle even when broken
or unwired; a missing selected socket is a `missing_input` error with **no fallback** to any other wired branch. The
window runs each pass as a snapshot evaluation job on a window-owned single-thread `QThreadPool` after a short
debounce (`config.COMPOSITOR_EVAL_MS`, 120 ms); the linear result is cached per node within the session cache and
each Output's result is kept for its viewer. The toolbar carries a compact
**Evaluation frame** control (`window.frame_spin`, 0–100000, default 0): the frame is session state (never persisted
in QSettings), every evaluation pass carries it into the context (`window.frame` / `set_frame`), a different source
path resets it to 0 before evaluating, and a same-path refresh keeps it; frame changes leave the graph and its undo
history untouched (WP4-5). The facts panel names the source path in the source block, and the Composite block always
names the active Output, its actual `W × H` and the current frame (`Frame N`); selecting another Output refreshes both
blocks and the status bar without re-evaluating, and a missing source replaces stale facts with the load error
(WP4-7). Only the viewers are downscaled;
the working image stays at full resolution (4K float RGBA is ≈ 256 MB — the compositor is honest about that).
Generators (Ramp, Checker, Noise, Shape …) use the source / project resolution passed in the evaluation context, so a
generator feeding an Output is the size of the render.

Raster domains are explicit (WP3-2): every value keeps its own `(H, W)` through the node conversions — a crop or
resize output stays at its own dimensions downstream instead of being stretched back to the source canvas. Every
node kind has a `DomainPolicy(policy, domain_input, fit_aux_inputs)` declaration in `nodes.DOMAIN_POLICIES`
(checked for full coverage by `domain_coverage_problems`); the five policies are:

| Policy | Output domain / resolution rule |
|---|---|
| `inherit` | Keep the primary input socket's domain (the first spatial input; the declared `domain_input` when a kind names one). Grades, pointwise filters, spatial filters, masks and channel utilities use this. |
| `generator` | Always use the source / reference resolution `(context.height, context.width)`. Generators do not inherit an upstream image and are not resized by an unrelated Resize elsewhere in the graph. |
| `explicit` | The processor chooses its output dimensions from its own parameters (`crop`, `resize`, `reformat`, `rotate90`, `tile`, `border_extend`). |
| `combine` | The declared `domain_input` socket owns the output domain; when it is missing or carries no spatial array, fall back to the context resolution and record a diagnostic. |
| `data` | Boundary-only nodes with no spatial image output (`viewer`). |

The conversion helpers (`nodes.to_image` / `to_mask` / `to_scalar` / `to_vector`) take an optional `domain=(height,
width)` and resample only on an explicit `fit=True`; `resolve_domain` implements the per-kind precedence above and
`process_node` never coerces outputs back to the context. It validates output shapes and channels, and records a
diagnostic on the context when a required primary input is absent.

Explicit geometry owns its output raster and validates dimensions before allocating (WP3-3): `nodes.MAX_IMAGE_DIMENSION`
is **8192**, and `resize`, `reformat`, `rotate90`, `crop`, `tile` and `border_extend` raise `ValueError` naming the
offending dimension (`width`, `height`, `tile` or `border`) for non-positive, negative or over-limit sizes instead of
clamping. Formulas and defaults:

| Node | Output dimensions (from input `W × H`) | Defaults and notes |
|---|---|---|
| `crop` | `x0 = min(W-1, max(0, round(x*(W-1))))`, `x1 = min(W, max(x0+1, round((x+w)*W)))`, likewise for y; size `(x1-x0) × (y1-y0)`, always at least one pixel | `x=0`, `y=0`, `width=1`, `height=1`, `feather=0`; feather preserves the cropped dimensions and multiplies alpha by a cropped-shape smoothstep matte (centre alpha preserved, border fading to 0, unsafe RGB cleared) |
| `resize` | exact `(width, height)` | `width=1920`, `height=1080`, `filter=Bilinear` (`Nearest`, `Bilinear`, `Bicubic`); shared premultiplied sampler, transparent pixels land as RGB 0 and hidden RGB never bleeds into a visible pixel |
| `reformat` | `(width, height)` | `width=1920`, `height=1080`, `fit=Stretch`; `Fit` adds centred transparent letterbox/pillarbox padding, `Fill` aspect-preservingly scales then centres a crop on the explicit canvas (intermediate scaled size also validated) |
| `rotate90` | swaps `W`/`H` for `90°`/`270°`, unchanged for `0°`/`180°` | `turns=0°`; lossless contiguous copy |
| `tile` | `(W*x) × (H*y)`; with `mirror=True`, `(2*W*x) × (2*H*y)` | `x=2`, `y=2`, `mirror=False`; counts below 1 rejected, mirrored tiles form a 2×2 mirrored block |
| `border_extend` | `(W+left+right) × (H+top+bottom)` | `left=right=top=bottom=16`, `mode=Edge` (`Edge`, `Wrap`, `Transparent`); non-negative pads, lossless straight `np.pad` so hidden RGB under alpha 0 is copied with its pixel while alpha stays 0 |

This is an intentional dimension/appearance change for old graphs that relied on implicit stretching back to the
source canvas: outputs of these explicit geometry nodes keep their own dimensions, and nothing is automatically
stretched back to source resolution. To restore the old framing, insert an explicit `resize` or `reformat` after the
geometry node. The other geometry kinds preserve input dimensions and use the same alpha-safe resampling contract.

Generators and source / constant nodes own only the reference domain (WP3-4): `input`, `color`, `gradient`,
`checker`, `grid`, `noise`, `voronoi`, `wave`, `bricks`, `shape`, `read_image`, `constant_mask`, `noise_mask`, `time`,
`rectangle_mask`, `ellipse_mask` and `value` build their outputs from the evaluation `context.height` /
`context.width` and never inspect an upstream image shape. Generators always default to source/reference resolution:
their outputs are not inherited from or resized by an upstream canvas, so an unrelated Resize elsewhere in the graph
cannot change their raster or pattern grid. Image outputs are `(context.height, context.width, 4)` float32; mask /
scalar / value / time outputs (including `shape`'s `matte` and `noise` / `voronoi` / `wave`'s `value`) are 2-D
`(context.height, context.width)` float32. Mask generators (`rectangle_mask`, `ellipse_mask`) and patterns
(`gradient`, `checker`, `grid`, `bricks`) evaluate on the context grid; `noise` / `noise_mask` stay deterministic per
seed and resolution. `read_image` caches the raw source pixels by resolved path in the per-evaluation
`context.images` cache (no re-read on repeat calls) and resamples them through the shared alpha-safe `_resample_image`
sampler into the current context domain on every call, so transparent hidden RGB never bleeds into visible pixels and
changing context dimensions never returns a stale cached raster. Read Image paths are stored and displayed exactly as
written (WP4-2): `~` expands, absolute paths are used as-is and relative paths resolve against the source image's
directory — or the working directory when no source is open — and the stored parameter is never rewritten. An empty
path is transparent and never touches the file; a missing, unreadable or undecodable file records one structured
`read_image` diagnostic naming the node, the resolved path and the reason, isolated evaluation substitutes a
transparent output so other branches still render, and strict `evaluate` / `evaluate_all` raise `EvaluationError`.
Failed loads are not cached, so a file created after a failure is picked up by the next evaluation.
`time` emits `context.frame + offset` (WP4-4): the stored `"frame"` parameter is an offset (UI label "Offset",
default 0, clamped to `[0, 100000]` by its ParamSpec) added to the evaluation frame, so a fresh node at frame 0
emits 0; saved `"frame"` values remain offsets and are never rewritten, and the recipe renders them under the
retained `frame` key. `color_ramp` fits its scalar input to the context
domain; `matte_from_depth` remains an inherit kind, following the supplied depth field's shape and falling back to
the context domain when absent.

Combine and multi-input nodes resolve their output raster from the declared `domain_input` socket (WP3-5); this is
the combine socket/domain table (the primary socket rule is that `domain_input` names the one input whose array
shape owns the output domain):

| `domain_input` | Node kinds following that socket |
|---|---|
| `bg` | `mix`, `alpha_over`, `alpha_under`, `porter_duff`, `key_mix`, `light_wrap`, `premultiplied_merge` |
| `b` | `merge`, `dissolve`, `difference` |
| `a` | `mask_combine` |
| `image_a` | `z_combine`, `depth_merge` |
| `r` | `combine_rgba`, `combine_rgb`, `combine_pass` |
| `h` | `combine_hsva` |
| `input` | `copy_alpha`, `copy_rgb`, `set_alpha`, `displace`, `stmap`, `defocus`, `channel_boolean`, `chroma_key`, `difference_key`, `despill`, `edge_extend`, `holdout`, `mask_mix`, `stroke`, `drop_shadow`, `texture_overlay`, `math`, `scalar_mix`, `compare` |
| `input1` | `switch`, `switch_data` (select only the clamped `input{min(4, max(1, index))}` socket at runtime; `input1` is their metadata default) |

When the declared domain socket is missing or carries no spatial array, the node falls back to the evaluation
context resolution and records a diagnostic. Auxiliary spatial inputs of the fitting combine kinds
(`fit_aux_inputs=True`, every combine kind except the five non-fitting utilities) are resampled to the resolved
domain — images through the shared **alpha-safe** premultiplied sampler, masks / scalars / depths / vectors
bilinearly — so hidden RGB never bleeds and the context never overrides the output shape. Scalar-only utilities
(`math`, `scalar_mix`, `compare`) broadcast constants only and ignore mismatched spatial fields with a diagnostic
instead of resampling; `switch` / `switch_data` require only the clamped selected `input{index}` socket, pull and
process only that branch, and never fall back to another wired branch. A missing selected socket is a node-local
`missing_input` error: strict `evaluate` / `evaluate_all` raise `EvaluationError`, while isolated evaluation records
it once, adds the switch to `failed_nodes` and returns a transparent `(H, W, 4)` image or zero scalar at the context
resolution. Same-size graphs keep
their exact values; masks remain 2-D (no trailing channel axis).

The evaluator, viewers, facts and save honour actual output dimensions (WP3-6): `evaluate`, `evaluate_all` and
`GraphEvaluator.viewer_image` return each Output's upstream array at its own `(H, W, 4)` shape without coercing it to
the source context, so `crop`, `resize`, `reformat`, `rotate90`, `tile` and `border_extend` dimensions survive through
evaluation; separate Outputs may have different sizes in one graph, and an unwired Output still yields `None`. The
window paints each viewer at its own dimensions (preview scaling only to fit the node cell), shows the active
viewer's actual `W × H` in the Composite facts and status bar, and saves that active viewer's raw composite so PNG and
EXR files carry the evaluated dimensions. The recipe text format is unchanged and makes no single-source-dimension
claim. Canvas QImage creation handles non-contiguous arrays, extreme aspect ratios and empty arrays safely (empty
returns a null QImage and paints as "No input").

Nodes may be muted (`GraphNode.muted`, default `False`; copied by `GraphNode.copy()` and graph copies, and preserved
across graph replacement). `CompositorDocument.set_muted(node_id, muted)` / `toggle_muted(node_id)` update a mutable
node: they return whether the state changed and record one undo step and one listener call only on a real change;
unknown ids and protected `input` / `viewer` nodes are refused. `is_spliceable(kind)` is derived from the node specs
rather than a name list: a known, non-protected kind with exactly one image input and one image output (for example
`exposure`, `blur`, `premultiply`) can bypass inline. A connected muted spliceable node evaluates its input and returns
that exact `Value` unchanged for its sole output — no processor call, no array copy and no diagnostic — so downstream
nodes see the unmodified bypass. A muted non-spliceable node does not call its processor: every declared output gets
its typed safe default at the context domain (image zeros `(H, W, 4)`, mask / scalar / depth zeros `(H, W)`,
vector / colour zeros `(4,)`, all float32). Isolated evaluation (`GraphEvaluator(isolate=True)`, `evaluate_job`, or a
`GraphEvaluator` given a `diagnostics` sink) emits exactly one
`EvaluationDiagnostic(severity="warning", kind="muted", fatal=False, node_id=..., title=..., message=...)` per muted
node per evaluation, even when the node fans out to several viewers; `failed_nodes` contains only nodes with
`severity="error"` diagnostics. Legacy strict `evaluate` / `evaluate_all` return those defaults without raising and
without fabricating a diagnostics sink. A disconnected muted spliceable node returns safe defaults with one
`kind="muted"` warning mentioning the missing/disconnected input and is not added to `failed_nodes` in isolated
evaluation, whereas strict `evaluate` / `evaluate_all` raise `EvaluationError` with a `missing_input` diagnostic, just
as an unmuted disconnected node does. `CompositorGraph.validate()` is identical whether a node is muted or not: mute
never hides structural problems. Cache fingerprints include `bool(node.muted)`, muting bypasses the cache and discards
the node's unmuted cached entry, so stale output is never returned and unmuting recomputes.

Evaluation failures and shape failures are structured diagnostics (WP3-7). `fractalchemy/compositor/diagnostics.py`
is the single Qt-free definition of `EvaluationDiagnostic(severity, node_id, kind, title, message, detail="",
fatal=False)` and `EvaluationError(diagnostic)`; `evaluate` and the node registry import that shared model rather than
defining a second one. `GraphEvaluator(graph, image, source_path="", frame=0, *, isolate=False, diagnostics=None)` is
strict by default: processor exceptions, non-positive/over-limit explicit dimensions, malformed or missing output
arrays, wrong output channel/type counts and shape incompatibilities (shape-failure reporting) raise `EvaluationError`
carrying the node identity, title, message and original exception detail, and `evaluate`/`evaluate_all` preserve that
strict behaviour and their return signatures.
With `isolate=True` the evaluator catches each failing node once per pass, records one diagnostic, adds the node to
`failed_nodes` and substitutes typed context-domain safe defaults (transparent `(H, W, 4)` images, zero masks /
scalars / depths / vectors / colours), so downstream nodes and unrelated Output nodes keep evaluating and rendering.
In isolated evaluation, recoverable conditions (missing primary or combine domain sockets, mismatched scalar fields)
are structured warning records attached to their node; strict evaluation raises `EvaluationError` for a missing required
input (including a disconnected node and a muted disconnected spliceable node). `CompositorGraph.validate()` stays a
separate list of plain structural problem strings;
the window evaluates in isolated mode and shows a concise status — a "1 diagnostic" / "N diagnostics" count followed by
each message (without its detail line), cleared when a clean evaluation leaves nothing to report — then lists evaluation
diagnostics in their own "Diagnostics" group, separate from the "Validation" group (never merged), with the selected
node's diagnostics in Properties (WP4-3), so one failing branch never blanks unrelated viewers. Read Image load
failures, domain/shape failures and processor failures all travel through the one shared `EvaluationDiagnostic`
record.

Window evaluation is asynchronous (WP5-5). `CompositorWindow` owns the debounce `_timer`, a window-owned
single-thread `_worker_pool` (`QThreadPool`, never `QThreadPool.globalInstance()`), a monotonic
`_evaluation_generation` and a `_job_runner` callable that defaults to `evaluate_job` and is invoked off the GUI
thread with a **snapshot evaluation** payload: a graph snapshot, the source array, source path, frame, cache, cancel
callback and source token. The evaluation lifecycle is: every evaluation request advances the generation and restarts
the single-shot debounce timer (`config.COMPOSITOR_EVAL_MS`, 120 ms); the timer starts one snapshot evaluation job;
the result is applied only while its generation and source token are still current. Every newer request cancels the
older running job and `_apply_result(result, token)` discards stale generation/token results without touching
composites, facts, diagnostics or status. Worker exceptions become one error `EvaluationDiagnostic`
(`kind="evaluation"`, message includes the exception) and never crash the window. `hideEvent` and `closeEvent` call
the idempotent `_cleanup_evaluation()` teardown: it stops the timer, advances/cancels the generation, waits for the
owned pool/thread and releases the cache reference; the teardown guard (`compositor_leak_guard` /
`assert_compositor_clean`) asserts no timer or worker thread survives. Tests use the deterministic
`wait_for_evaluation(timeout=5.0)` / `evaluate_sync()` test seams and no sleeps; cancellation is cooperative and
checked per node and per input pull, **not inside C or SciPy calls**, so a long native call finishes before the next
cancellation check.

The session cache is window-owned and bounded (WP5-6): one `NodeCache(config.COMPOSITOR_CACHE_BYTES)` instance lives
on `window.cache` (config `COMPOSITOR_CACHE_BYTES` = 268435456 bytes / 256 MiB of stored output array bytes, evicted
least-recently-used (LRU) within an exact byte budget; cache arrays are deep-copied on `get` and `put` so entries
never share buffers) and is passed to every evaluation job, with no module-global cache. Cache keys are fingerprints
covering node `kind`, canonical `params`, ordered input fingerprints (with absent inputs marked), `source_token` and
source shape, `frame`, resolved `domain`, `muted` flag and evaluation `version`; changing any of those invalidates the
affected branch while unaffected sibling branches stay cached. Reloading the source (`open_with_path`, `refresh`,
`_read_source`) increments the monotonic `_source_token` reload token and clears the cache in place before
scheduling, so old pixels and dependents are never reused; the same `NodeCache` object stays alive. Graph replacing
actions (successful preset load, reset to default and the shared `replace_graph` path used by future import/recover
actions) also clear the existing cache in place and advance the evaluation generation, while undo/redo and ordinary
edits retain cached entries and rely on fingerprint invalidation. The cache is in-memory only: it is never stored in
QSettings and adds no QSettings cache keys. Selecting an Output via `canvas.select` updates the active viewer,
`window.composite`, facts and the canvas image from the stored `_composites` without scheduling a job, and saving
passes that raw active composite directly to the writer (no proxy array). Draft proxy preview is deferred and there
is no proxy path: evaluation and saves always use the full-resolution linear composite. `_cleanup_evaluation()`
releases cache ownership (`window.cache is None`); `bring_to_front` allocates a fresh bounded cache if the hidden
window is shown again.

## Image contract and alpha

Every `Value` travelling between processors is a **linear, straight-alpha `(H, W, 4)` float32 image** (or a typed
2-D float32 mask / scalar / depth plane, or a `(H, W, C)` float32 vector). Premultiplied data exists only
transiently inside the shared helpers in `compositor/alpha.py` — `premultiply`, `unpremultiply`, `safe_alpha`,
`run_premultiplied`, `run_gaussian`, `sample_plane`, `sample_premultiplied`, `shift_plane` and
`shift_premultiplied` — and every filter, resampling pass and composite returns straight-alpha float32 RGB. An
alpha is **unsafe** when it is non-finite or not strictly above the `1e-8` alpha epsilon (`ALPHA_EPSILON`);
`unpremultiply` then sets RGB to exactly `0` and copies alpha through unchanged instead of dividing (no warning,
no alpha clamp). Clamping to `0..1` happens only at the display / save edges, except for the explicitly documented
final output alpha of blend / composite nodes.

Every spatial operation — blur, resample, translation, and each coordinate warp (transform, corner pin, shear, polar,
kaleidoscope, twirl, ripple, displace, STMap, lens distortion) — runs through the shared helpers in
`compositor/alpha.py`: it premultiplies, interpolates, and unpremultiplies safely, so a transparent neighbour
contributes no colour, samples that leave the frame come back transparent with RGB exactly 0, and hidden RGB under an
alpha of zero never bleeds into a visible pixel. Mattes and displacement maps stay plain 2-D planes
(`sample_plane` / `shift_plane`). Flips, quarter turns, tiles, integer border padding (`edge` / `wrap` / transparent
zeros) and the wrap mode of Offset / Wrap interpolate nothing, so they stay per-channel and carry straight RGBA —
hidden RGB included — bit for bit.

The neighbourhood filters — `box_blur`, `median`, `bilateral`, `defocus`, `denoise`, `pixelate`, the average-shift
blurs (`motion_blur` / `directional_blur`), `zoom_blur` and `radial_blur` — follow the same contract: RGB and alpha
are filtered together in premultiplied space and unpremultiplied once at the end, so hidden RGB under alpha 0 never
contributes and average-shift copies sum without darkening partially covered pixels. **Morphology** (`erode` /
`dilate` / `open` / `close`) filters **all four premultiplied RGBA channels** (not alpha alone), then safely
unpremultiplies: near opaque, transparent and semi-transparent edges the structuring element clips colour as well as
coverage. That RGBA/colour change for semi-transparent pixels is an intentional appearance correction, not an
alpha-only operation; zero radius / size / strength / amount remain exact no-ops.

Blend and composite nodes use **W3C-style premultiplied source-over maths** and return straight-alpha RGB. The
straight blend function `B(Cb, Cs)` is evaluated on un-premultiplied colours with no pre-clamp for all 15 modes
(`Over`, `Add`, `Subtract`, `Multiply`, `Screen`, `Overlay`, `Soft Light`, `Hard Light`, `Difference`, `Exclusion`,
`Min`, `Max`, `Divide`, `Colour Dodge`, `Colour Burn`); the three risky modes use pinned guarded denominators
(`abs(Cb) > 1e-8`, `1 - Cs > 1e-8`, `Cs > 1e-8`) so zero/negative/HDR inputs stay finite. With `Cs` / `Cb` the
straight colours, `as = fg.a * factor * clip(mask, 0, 1)` the effective source alpha (mask only when supplied) and
`ab = bg.a`, the composite computes

    co     = as * (1 - ab) * Cs + as * ab * B(Cb, Cs) + (1 - as) * ab * Cb
    ao_raw = as + ab * (1 - as)

then returns straight RGB through the shared `alpha.unpremultiply` helper (`co / ao_raw` where `ao_raw` is finite
and above the `1e-8` alpha epsilon, otherwise RGB exactly `0`), with output alpha clipped to `0..1`. Factor and mask
scale source alpha only; colours, backdrop alpha and factor are not pre-clamped, and hidden RGB under transparent
pixels never contributes. `mix` / `merge`, `alpha_over` / `alpha_under` (whose existing background-as-source call
order is preserved), `key_mix`, `texture_overlay`, `light_wrap`, `drop_shadow`, `stroke`, `dissolve`,
`difference` and `premultiplied_merge` are covered: `stroke` decodes its colour parameter to linear and composites
the ring as source over the image; `dissolve` interpolates premultiplied RGBA and safely unpremultiplies;
`difference` keeps its absolute straight channel difference × gain with the first input's alpha and zeroes unsafe
RGB; `light_wrap` adds the shared premultiplied blurred background weighted by inverse foreground alpha;
`drop_shadow` composites the image over a shadow filled with its linearised `color` parameter (default
`#000000` black) whose alpha is the shifted/blurred matte × opacity;
`premultiplied_merge` remains the explicit pointwise premultiply operation (`RGB × alpha`, alpha unchanged — no
double premultiply; its declared background socket and `factor` stay for graph compatibility), and the pointwise
`premultiply` / `unpremultiply` nodes call the shared helpers directly.

The `porter_duff` node implements exactly its six declared modes — `Over`, `In`, `Out`, `Atop`, `Xor`, `Under`
— with straight-alpha reference formulas and the same safe unpremultiply (`RGB = co / ao` where `ao` is finite
and `> 1e-8`, otherwise `0`; output alpha `clip(ao, 0, 1)`). `Over` and `Under` delegate to the shared
source-over helper (`Under` composites the background as source over the foreground backdrop); `In`, `Out`,
`Atop` and `Xor` compute their `co`/`ao` once and return straight float32 RGBA, with RGB exactly 0 wherever
output alpha is unsafe. Mode names, `fg`/`bg` sockets and the `Over` default are unchanged; unknown modes are
rejected rather than silently falling back.

Every node kind declares its alpha family in `ALPHA_CLASSIFICATIONS` (`compositor/nodes.py`) — one of
`pointwise`, `spatial`, `composite`, `explicit` or `raw` — returning it through `alpha_category`; the
`alpha_coverage_problems` helper and the coverage test / classification guard
(`tests/test_compositor_alpha.py::test_every_node_kind_has_alpha_classification`) fail when a kind is missing or
mis-categorised (the `raw` set is exactly `input`, `viewer`, `time`, `value`, `math`, `map_range`, `scalar_clamp`,
`scalar_mix`, `compare` and `switch_data`). The same audit zeroes hidden RGB on the alpha/matte and channel nodes
(`shape`, `set_alpha`, `alpha_from_luma`, `invert_alpha`, `copy_alpha`, `copy_rgb`, `alpha_threshold`,
`channel_boolean`, `set_channel`, `shuffle`, `combine_rgba`, `combine_hsva`, feathered `crop`, and `invert` with
alpha selected) whenever alpha is unsafe, while mask/matte sockets stay 2-D float32 planes. An AST guard in that
test module rejects ad-hoc RGB×alpha multiplication or local `1e-8` thresholds outside the shared alpha helpers
and the explicit `premultiply` / `unpremultiply` wrappers.

**Affected node families and intentional appearance change.** Graphs that carried transparent bright hidden RGB
or relied on the old ad-hoc semi-transparent blending intentionally look different now: filters and morphology,
resampling / geometry, compositing / blending, and keying / matte / mask paths all follow the corrected alpha
contract, while fully opaque grading and compositing outputs are numerically unchanged.

* **Filters and morphology** — `blur`, `box_blur`, `median`, `bilateral`, `defocus`, `motion_blur`,
  `directional_blur`, `zoom_blur`, `radial_blur`, `glow`, `fog_glow`, `streaks`, `high_pass`, `low_pass`,
  `sharpen`, `diffusion`, `denoise`, `pixelate`, `edge_detect`, `emboss`, `erode`, `dilate`, `open`, `close`.
  Filtering runs on premultiplied RGBA; morphology filters RGBA colour as well as coverage.
* **Resampling and geometry** — `transform`, `crop`, `resize`, `reformat`, `corner_pin`, `mirror`, `rotate90`,
  `offset_wrap`, `tile`, `border_extend`, `shear`, `polar`, `kaleidoscope`, `twirl`, `ripple`, `displace`,
  `stmap`, `lens_distortion`. Interpolating nodes resample premultiplied; lossless flips, turns, tiles, integer
  border padding and the wrap mode of Offset / Wrap remain per-channel and preserve hidden RGB bit for bit.
* **Compositing and blending** — `mix`, `merge`, `alpha_over`, `alpha_under`, `porter_duff`, `key_mix`,
  `drop_shadow`, `stroke`, `texture_overlay`, `difference`, `dissolve`, `light_wrap`, `z_combine`, `depth_merge`,
  `premultiplied_merge`. Semi-transparent blends and composites use the W3C-style source-over equation and the
  explicit six-mode Porter-Duff reference formulas; hidden RGB under transparent output is exactly 0.
* **Keying, mattes and masks** — `luma_key`, `chroma_key`, `difference_key`, `despill` / `spill_suppress`,
  `edge_extend`, `holdout`, `mask_mix`, `alpha_matte`, `matte_cleanup`, `mask_blur`, `shape`, and the alpha/matte
  channel nodes listed above. Mask and matte outputs remain 2-D float32 planes and never pick up an RGB channel.

The coverage test, the AST duplicate-premultiply guard and the pinned references in `tests/test_compositor_alpha.py`
verify per-kind classification, fringe paths, blend/Porter-Duff formulas and unchanged opaque results. See the WP4
changes and migration notes below for colour-parameter linearisation and frame/source changes; those notes
intentionally leave this alpha contract unchanged.

## WP4 changes and migration notes

This section collects every intentional WP4 appearance/behaviour change for graphs saved by earlier versions; each
item is stated once here. The WP2 alpha correction and the WP3 dimension change are documented in their own
sections above, and WP8-3 consolidates all appearance changes into the final migration section.

* **Colour parameters are linearised at consumption** (WP4-1). Colour parameters stay stored and edited as
  display-coded sRGB hex, but every colour-consuming node now decodes the RGB once through the shared sRGB EOTF,
  so `#808080` renders as linear `≈0.2159` (about `0.216`) instead of display `0.5`. Old graphs therefore
  intentionally darken in the mid-tones; `#000000` and `#ffffff` are unchanged, and nothing is rewritten — the
  migration happens purely at consumption (see the colour table above).
* **Read Image resolves relative paths against the source and reports failures** (WP4-2). Relative paths resolve
  against the source image's directory (the working directory when no source is open), `~` expands and the stored
  parameter is never rewritten. A missing, unreadable or undecodable file records one `read_image` diagnostic
  naming the node, the resolved path and the reason — it no longer vanishes without a word; isolated evaluation
  still substitutes a transparent output so other viewers keep rendering (see the diagnostics section above).
* **Time emits frame + offset, and the window has a frame control** (WP4-4, WP4-5). The stored `"frame"` parameter
  key is retained but now means an offset (UI label "Offset", default 0): the node emits `context.frame + offset`,
  so old graphs behave exactly as before at frame 0. The toolbar **Frame** control (default 0) drives the
  evaluation frame; it is session state (never persisted), resets to 0 when a different source path opens, and
  changing it never touches the graph or its undo history.
* **Switching the source clears undo/redo** (WP4-6). The node setup is kept and stored under the new path, but the
  undo/redo history resets — a switch is a fresh edit session, not an undoable step; a same-path refresh keeps the
  history.
* **Diagnostics are visible in the UI** (WP4-3, WP4-7). Evaluation and load failures appear as structured
  diagnostics: a concise count in the status bar, a "Diagnostics" group in the facts panel separate from the
  "Validation" group, and the selected node's diagnostics in Properties.

None of these changes touch the alpha contract above: colour decoding preserves `#rrggbbaa` alpha, Read Image
fallbacks keep alpha 0, and frame/undo changes are session state only.

## Migration and intentional appearance changes

This is the consolidated migration guide for graphs saved by earlier compositor builds (WP8-3). Every intentional
appearance or behaviour change is stated once here; unmentioned behaviour, opaque grading and the renderer's normal
output are unchanged.

* **(a) Alpha-correct filters, resampling and compositing.** All filters, resampling / geometry and compositing now
  follow the linear straight-alpha image contract: alpha-safe helpers premultiply transiently, hidden RGB under
  alpha 0 never bleeds, and unsafe alpha is anything not strictly above the `1e-8` epsilon (`ALPHA_EPSILON`).
  The six-mode Porter-Duff node (`Over`, `In`, `Out`, `Atop`, `Xor`, `Under`) and all 15 blend modes use the pinned
  straight-alpha reference formulas, so semi-transparent blends intentionally change. Morphology (`erode`,
  `dilate`, `open`, `close`) filters **premultiplied RGBA** (all four channels), so edge colour changes are an
  intentional appearance correction rather than an alpha-only operation. Hidden RGB is zeroed wherever output
  alpha is unsafe; fully opaque grading and compositing outputs are numerically unchanged. The affected families
  are filters and morphology, resampling / geometry, compositing / blending, and keying / matte / mask paths.
* **(b) Colour parameters are linearised at consumption.** Colour parameters stay display-coded sRGB hex
  (`#rrggbb` / `#rrggbbaa`), decoded once through the shared sRGB EOTF (`decode_colour_param`, alpha untouched):
  `#808080` now renders as linear `≈0.2159` (about `0.216`, exact `≈0.2158605`), so mid-tones intentionally
  darken. White and black endpoints are unchanged (`#ffffff` stays 1, `#000000` stays 0). `color_space` remains
  an explicit `sRGB → linear` / `Linear → sRGB` node and is never inserted automatically or applied twice to
  colour parameters.
* **(c) Scene-linear EXR and display-referred LDR.** Compositor EXR saves are scene-linear HDR float written
  through `save_linear_image` (no display coding, no uint16 quantisation); transparent saves write associated
  (premultiplied) alpha and record `fractalchemy:colorspace` as scene-linear plus `fractalchemy:alpha` as
  associated. The save dialog defaults to 32-bit float; depth **16 is half** (`float16`) and every other depth is
  float32, with an explicit 16-bit pick preserved across format switches. Display-referred LDR formats (PNG,
  TIFF, JPEG, …) go through the **display-transform registry** for both preview and save; the initial transform
  is `"srgb"` / *Standard sRGB* (`compositor/display_transform`). The renderer's own output is separate and
  unchanged.
* **(d) Time offset and frame control.** The Time node's stored `frame` key is retained as an offset: the old
  default 1 is gone and the default offset is 0. The node emits `context.frame + offset`; the saved `frame`
  parameter is never rewritten and the recipe keeps the `frame` key. The UI labels it "Offset", and the toolbar
  **Frame** control defaults to 0 and is session state (never persisted in QSettings).
* **(e) Source switch clears undo/redo.** A source switch keeps the graph (the same node setup is stored under the
  new path) but clears undo/redo — the new path starts a fresh edit session, so prior edits cannot be undone.
  A same-path refresh keeps the history.
* **(f) Read Image relative paths and diagnostics.** Relative paths resolve against the source image's
  directory (the working directory when no source is open), `~` expands, and the stored parameter is never
  rewritten / stored unchanged. A missing, unreadable or undecodable file records one `read_image` diagnostic
  naming the node, resolved path and reason; isolated evaluation still substitutes a transparent output.
* **(g) Schema v3, storage, files and no proxy path.** Graphs serialise as schema version 3 with exact keys
  `version`, `counter`, `title`, `nodes`, `links` (nodes `id`, `kind`, `x`, `y`, `params`, `title`, `muted`;
  links `source`, `target`, `source_socket`, `target_socket`). The tolerant reader (`CompositorGraph.from_dict`)
  migrates v1/v2 QSettings/preset/undo graphs and skips malformed entries; the strict reader
  (`parse_graph_strict`) accepts only exact schema v3 for graph files, effects and embedded graphs. QSettings keys
  are preserved: `compositor/graphs`, `compositor/presets`, `compositor/display_transform` and
  `compositor/geometry`; render-window handoffs still pass only the image path. File formats: `.fcomp.json`
  standalone graphs, `.fxe.json` effect fragments, embedded graph JSON in PNG (`fractalchemy_graph` tEXt), EXR
  (`fractalchemy:graph` attribute) and SVG (`<!--fractalchemy_graph` comment), while TIFF, JPEG, WebP, AVIF, HEIF,
  JXL and BMP remain recipe-only. There is **no proxy path**: evaluation and saves always use the full-resolution
  linear composite, and draft proxy preview is deferred.
* **(h) Renderer normal path unchanged.** The renderer's `save_image`, `SaveOptions()` defaults (depth 8,
  transparent False, quality 95, lossless False, parameters `""`, attributes `{}`, parameters_key `"flame"`,
  graph_json `""`), `OutputPanel` defaults (display-referred 16-bit, EXR default 16) and renderer dialogs are
  unchanged; the compositor's linear EXR path is additive.

### Pinned-test update ledger

The pinned tests that changed during the programme, with the owning task and final assertion (also audited by
`tests/test_compositor_docs.py`):

| Pinned location / test (current tree) | Owning task | Final state |
|---|---|---|
| `tests/test_compositor.py::test_display_conversion_uses_the_srgb_curve` | WP1-1 / WP1-4 | Passes unchanged with the same numeric assertions `0.7354`, `48192`, `65535` (re-exports preserve outputs). |
| `tests/test_compositor.py::test_setting_a_new_source_keeps_the_graph_and_its_history` | WP4-6 | Original function name retained; graph/node retained, `can_undo` / `can_redo` false after the switch, listener fires once, same-path switch keeps history, prior edits cannot be undone; docstring notes this ledger. |
| `tests/test_compositor_typed.py::test_read_image_node_is_optional_and_degrades_to_transparent` | WP4-2 | Still returns transparent `(12, 16, 4)` with alpha 0 and now also emits one `EvaluationDiagnostic` naming node id, resolved path and reason. |
| `tests/test_compositor_typed.py::test_serialisation_keeps_every_socket_and_round_trips` | WP6-1 | Asserts `data["version"] == 3` and the exact v3 keys; round-trip equality; no v2 expectation remains. |
| `tests/test_compositor_window.py` `save_composite` monkeypatch lambdas | WP1-4 | Accept six arguments (`*args` or explicit `display_transform`) and the window passes the selected transform; no five-positional-argument lambda remains. |
| `tests/test_compositor_window.py::test_saving_writes_png_and_exr_with_the_recipe` | WP1-4 | PNG/TIFF remain recipe-bearing display LDR; EXR asserts scene-linear metadata/values and recipe. |
| `tests/test_compositor_window.py::test_the_save_dialog_builds_and_exposes_its_choices` | WP1-4 | EXR default depth 32; explicit 16 preserved; renderer `OutputPanel` default unchanged. |
| `tests/test_compositor_window.py::test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path` | WP4-6 | Node setup persists to the new path; undo/redo disabled; prior edits cannot be undone. |
| Switch validation expectations (no original switch test) | WP5-3 | `test_validation_accepts_unselected_unwired_switch_sockets_and_reports_selected` and `test_lazy_switch_evaluates_only_selected_branch`: unselected sockets optional, missing selected socket problem / no fallback. |
| All `_evaluate_now` callers (16 occurrences; helper originally at `tests/test_compositor_window.py`) | WP5-5 | Helper and direct callers removed; every call site awaits `wait_for_evaluation(5.0)` or `evaluate_sync()`; no direct `_timer.stop(); _evaluate()` call remains. |
| No original Time-default test (new: `test_time_default_params_and_label_are_offset_zero`, `test_time_emits_context_frame_plus_stored_offset`) | WP4-4 | New tests assert `default_params("time") == {"frame": 0}`, output `context.frame + offset`, retained `frame` key and the old default 1 gone. |

## Node kinds

Every kind declares its category, description, search keywords, typed inputs and outputs, and its parameters with
kind, range and default (`NODE_KINDS` in `compositor/nodes.py`; 142 are addable). Processor functions are registered by
key and always return every declared output, filling unconnected inputs with sensible defaults (transparent black,
zero vectors, the input itself), so a half-wired graph still previews. Parameters are `float`, `int`, `bool`, `enum`,
`color`, `text` or `file`; `clamp` coerces and ranges each value, `fraction` / `value_at` drive log sliders, and
`format` renders a readable recipe value.

| category | kinds (examples) |
|---|---|
| Source | Read Image, Colour Ramp, Gradient, Checker, Noise, Shape |
| Colour | Exposure, Gamma, Contrast, Saturation, Levels, Curves, Colour Balance, Hue / Saturation, Invert |
| Filter | Blur, Sharpen, Glow, Fog Glow, Defocus, Median, Erode / Dilate |
| Transform | Transform, Crop, Reformat, Corner Pin, Displace, Mirror, Rotate 90 |
| Channels | Shuffle, Separate / Combine RGBA, Set Alpha, Premultiply, Copy RGB / Alpha |
| Composite | Mix, Merge, Alpha Over, Difference, Light Wrap, Drop Shadow, Texture Overlay |
| Mask | Luma / Chroma / Difference Key, Mask Blur, Mask Levels, Alpha Matte, Matte from Depth |
| Utility | Math, Map Range, Value Mix, Switch Value, Value, Time |

The original grading set remains the reference for the linear maths:

| kind | parameters | operation (linear float32) |
|---|---|---|
| `exposure` | `gain` 0.05–8, default 1 (log slider) | RGB × gain |
| `gamma` | `exponent` 0.2–5, default 1 | RGB ** (1 / exponent) |
| `contrast` | `amount` 0–3, default 1 | 0.5 + (RGB − 0.5) × amount (pivot 0.5, linear) |
| `saturation` | `amount` 0–3, default 1 | lum + (RGB − lum) × amount (Rec.709 luma) |
| `blur` | `radius` 0–25 px, default 0 | Gaussian blur in premultiplied space (transparent edges do not darken) |

Only kinds with exactly one image input and one image output (`splices_into_a_wire`) may be spliced into a wire; a
multi-port node dropped on a wire is added beside it. Sockets widen along the safe-conversion table in
`graph.sockets_compatible`: image, mask, scalar, depth and vector may all become an image / mask / scalar / depth
plane, and a vector may only come from an image, another vector or a constant colour (a matte is not a motion field);
nothing may collapse into a colour.

## EXR handling

OpenEXR files are read with the existing readers (`solid/hdri.py::read_exr_planes` for the planes and
`render/exr.py::read_exr_attributes` for the header), so none / ZIP / ZIPS compression and uint / half / float data are
all understood. Channels are mapped plainly (R→R, G→G, B→B, A→A); a missing colour channel falls back to `Y` or the
first plane as grey; a missing alpha is opaque.

* **Our own renders** record `fractalchemy:colorspace` and `fractalchemy:alpha`; those attributes are the authority.
  Transparent renders are written with associated (premultiplied) alpha and are unpremultiplied on load.
* **A foreign EXR** without those attributes is treated as linear Rec.709 / sRGB primaries with associated alpha — the
  conventional interpretation — and the facts panel says that this was assumed.

## Saving

*Save* (`Ctrl+S`) writes the **active Output's** composite (the selected Output, or the first one); the **first** save
asks where (*Save As…*, `Ctrl+Shift+S`), defaulting to `<source stem>-composited.png` beside the render — it never
overwrites the source render. Later saves reuse that file,
format and encoding, and *Save As…* writes another version under a new name. Both call the shared
`render/output.py` writer, so formats and limits match every render, but the compositor splits the save/display
boundary by format:

* **OpenEXR** — written scene-linear through the additive `render/output.py::save_linear_image` entry point: the
  composite's linear float values are stored directly (no display coding and no uint16 quantisation), so HDR values
  above 1 and full float precision survive. Transparent saves write associated (premultiplied) alpha and record
  `fractalchemy:colorspace` as scene-linear plus `fractalchemy:alpha` as associated; the compositor's EXR save dialog
  defaults to **32-bit float** while still offering an explicit **16-bit half** choice (a user's 16-bit pick is
  preserved across format switches).
* **Display-referred formats** (PNG, TIFF, JPEG, …) — converted to display-referred uint16 first with
  `to_display_uint16(composite, display_transform)` and then written by the renderer's `save_image`. Both the canvas
  preview (`to_display_rgba8`) and LDR saves go through the **display-transform registry** in
  `compositor/colour.py`, whose initial registered transform is `"srgb"` labelled *Standard sRGB*; changing the
  transform re-converts cached linear composites for preview without re-evaluating the graph. The toolbar's
  display-transform selector (`display_transform_combo`) lists every registered transform (label as text, id as
  data); changing it re-renders the previews from the stored raw arrays and persists immediately. The selected id is
  persisted under the settings key `compositor/display_transform` (unknown or malformed values fall back to sRGB
  silently).
* **Recipe** — the grading recipe (the node list in order with its parameters, plus the source path) is embedded as
  plain text on both paths (PNG tEXt keyword `flame` — `render/png_tiff.PARAMETERS_KEY` — JPEG comment, TIFF
  description, EXR attribute / parameters block).
* **Machine-readable graph** — compositor saves also embed the schema-v3 graph JSON via the additive
  `SaveOptions.graph_json` field (`save_composite(..., *, graph_json=...)`, forwarded by the window):
  PNG `tEXt` keyword `fractalchemy_graph`, EXR attribute `fractalchemy:graph`, and an SVG comment
  `<!--fractalchemy_graph\n{json}\n-->` immediately after the recipe comment (every ASCII hyphen in the SVG JSON is
  escaped as `\u002d` so an XML comment can never contain `--`). The JSON is always `sort_keys=True,
  ensure_ascii=True`; recipe-only formats (TIFF, JPEG, WebP, AVIF, HEIF, JXL, BMP) never carry or return it, and an
  empty `graph_json` leaves bytes identical to the pre-baseline writer. `render/output.read_embedded_graph_json(path)`
  returns the raw metadata string whenever present (even malformed) or `None`; `compositor/io.read_embedded_graph`
  parses it with `parse_graph_strict`, validates connectivity and returns `(graph, None)` or `(None, error_text)`
  without raising or falling back to recipe data. Existing recipe readers still read only the first comment/chunk.
* **Renderer output unchanged** — render windows keep their own `OutputPanel` defaults (16-bit, display-referred)
  and shared `save_image` colour pipeline; the compositor's linear EXR path is additive and does not alter what the
  renderer writes.
* Overwriting an existing file asks first, as in the render windows.

## Persistence

Graphs live in `QSettings` under `compositor/graphs`:

```json
{"<source path>": {…graph…}, "": {…the default graph…}}
```

Every edit writes the current graph under its source path; switching the source stores the kept setup under the new
path too. Graphs serialise as schema version 3 with exact keys: top level `version` (3), `counter`, `title`,
`nodes` and `links`; each node `id`, `kind`, `x`, `y`, `params`, `title` and `muted`; each link `source`, `target`,
`source_socket` and `target_socket`. The tolerant reader (`CompositorGraph.from_dict`, used by QSettings, presets and
undo snapshots) loads v1/v2/v3 graphs, ignores unknown fields, skips malformed entries, accepts the legacy node
`title_override` alias (the on-disk `title` wins when both are present), coerces non-string titles to empty, defaults
missing muted to `False`, and migrates socket-less version-1 links onto the primary image sockets, so old sessions and
presets keep opening. The strict reader `parse_graph_strict` (for graph-file import, effects and embedded graphs)
accepts only exact schema-v3 objects/JSON, validates node kinds/coordinates/complete params and typed link sockets,
self-links/cycles/duplicate target sockets, and raises `ValueError` without returning a partial graph; it deliberately
leaves connectivity checks to `validate()`. `save_graph` / `load_graph` and `save_preset` / `load_presets` preserve
graph titles, node titles, mute state, counter and explicit sockets while graphs and presets saved before those fields
existed load with empty titles and unmuted nodes. Opening a path in a fresh compositor restores its stored graph (or a fresh one), while changing the source of
an open compositor never resets it. Named node setups live separately under `compositor/presets` as
`{"<name>": {…graph…}}`, independent of any source path. The window geometry is stored under `compositor/geometry`, and
the selected display transform is stored under `compositor/display_transform`.

Standalone graph files (`.fcomp.json`) are strict UTF-8 canonical JSON with exactly `{"format", "version", "graph"}`:
`format` is `"fractalchemy-compositor-graph"`, `version` is integer `3`, and `graph` is the schema-v3 dict above.
`io.export_graph` writes a temp file in the destination directory, fsyncs it and atomically replaces the target (no
trailing newline; identical graphs give identical bytes; errors clean up and leave an existing target intact).
`io.import_graph` parses JSON, checks the exact envelope, kind/type/version, runs `parse_graph_strict` (never the
tolerant reader) and requires `validate() == []`, raising `ValueError` naming the failing category without changing any
file; IO errors propagate as `OSError`. Graph files are independent of QSettings: importing replaces the graph and
persists it only through the normal per-source graph store; presets and the preset store are untouched. The graph is
not a sidecar of a rendered image and does not count as "saving" in the File sense; undo history is not stored,
and the session evaluation cache is never persisted (no QSettings cache keys).

Effect fragments (`.fxe.json`) are reusable node snippets with exact schema keys `format` / `version` / `name` /
`title` / `description` / `nodes` / `links`: `format` is `"fractalchemy-compositor-effect"`, `version` is integer
`1`, nodes use the v3 node keys plus two fixed virtual boundary nodes — `__input__` kind `__effect_input__` (one
image output `output`, title `Input`, empty params) and `__output__` kind `__effect_output__` (one image input
`input`, title `Output`, empty params). Validation requires exactly one of each virtual boundary, at least one real
non-Input/Viewer node with a known removable kind, unique ids, complete strictly typed parameters, known compatible
sockets, no cycles, one Image boundary link from the virtual input and one into the virtual output, and every real
node on a path from the virtual input or a source generator to the virtual output; muted nodes and scalar utility
chains are allowed. `extract_effect` copies the selected induced subgraph (preserving internal links, params, titles
and mute state, translating real positions to min `0,0`), requires exactly one external incoming and one external
outgoing boundary link, and defaults `title` to `name` and `description` to `""`. `apply_effect_to_graph` validates
the fragment and the live Image link before mutating anything, clones real nodes with fresh ids and deep-copied
params/titles/mute state relative to the target, rewires the selected link through the fragment, and returns the
inserted ids in fragment order; `CompositorDocument.apply_effect` performs it as one undo step. `load_effect_file` /
`save_effect_file` read and atomically write canonical UTF-8 JSON (`sort_keys=True, ensure_ascii=True, compact
separators`, no trailing newline), and `ensure_effect_extension` appends `.fxe.json` unless the name already ends
with it (case-sensitive). Built-in effects are package data under `fractalchemy/compositor/builtin_effects/`, loaded
in sorted file-name order with `importlib.resources` (never from the working directory and never writing files):

| Name / title | Description |
|---|---|
| Black & White | Desaturates to Rec. 709 luma and adds a gentle contrast boost. |
| Crisp Detail | Sharpens fine edges and tightens the black and white points. |
| Soft Bloom | Adds a restrained highlight glow softened with light diffusion. |
| Warm Film Grade | Warms the white balance and lifts saturation with mild contrast. |

`builtin_effects()` returns fresh validated copies each call; `_load_builtin_directory` reads every `*.fxe.json` in
a directory sorted and fails loudly with `ValueError` naming the offending file on malformed JSON/schema/validation,
or on an empty directory (missing/read errors propagate). Loading never writes files.

## Integration

* The main window owns `self.compositor = CompositorWindow(self, settings)` (eagerly, like the render window) and hides
  it in the quit flow.
* `JobWindowBase` gained `_extra_buttons()` (default `[]`) and `_refresh_extra_controls()`; the render windows insert
  their **Compositor** button before *Close* and enable it only when a finished outcome left an existing file on disk:
  * **Render Image** — `last_outcome.path`, and the outcome is cleared when another flame is loaded.
  * **Render Animation** — the last existing file in `outcome.frames`; when a video was encoded with `keep_frames=False`
    no frames remain and the button is disabled.
  * **3D Editor** — the saved image path (`SolidOutcome.path`), cleared when a different scene is loaded.
  * **Render Fragment** — the saved image path (`FragOutcome.path`), cleared when another fragment tab is prepared.
* The render window passes only the path; the compositor re-reads the file on entry and on *Refresh*. A stopped render
  that wrote no file therefore disables the button, and a file deleted since the render degrades to "source missing".
* `ui/main_window.ui` declares `actionCompositor` (shortcut `Ctrl+Alt+1`), placed in *Windows* and the toolbar after
  *Render Image*; it calls `show_compositor`.

## Files

```
fractalchemy/compositor/          Qt-free core (only io.py touches QSettings)
├── __init__.py                  exports
├── images.py                    LoadedImage, load_image — always from the hard drive
├── alpha.py                     premultiply / unpremultiply / safe_alpha / run_premultiplied / run_gaussian /
│                                sample_plane / sample_premultiplied / shift_plane / shift_premultiplied
├── colour.py                    sRGB transfer, colour-parameter decoding, display-transform registry + display edges
├── clipboard.py                 the node clipboard: selection_payload, canonical JSON, the strict payload validator
├── diagnostics.py               EvaluationDiagnostic / EvaluationError — the single Qt-free diagnostic model
├── nodes.py                     NODE_KINDS, SocketSpec / SocketType, ParamSpec, the numpy processors
├── graph.py                     GraphNode, typed Link, CompositorGraph, socket compatibility
├── evaluate.py                  GraphEvaluator, evaluate, evaluate_all, to_display_uint16, recipe
├── document.py                  CompositorDocument — edits, gesture undo, listeners
├── effects.py                   EffectFragment, extract/apply effect, built-in effects and effect files
├── builtin_effects/             packaged `*.fxe.json` built-in effects
└── io.py                        to/from dict, per-source graphs, presets and the display-transform setting

fractalchemy/ui/compositor/      the Qt window
├── __init__.py
├── window.py                    CompositorWindow (toolbar, canvas, facts, properties, Add Viewer, saves, async worker seam)
├── add_menu.py                  AddNodeMenu — the searchable, category-aware add-node popup
├── canvas.py                    GraphCanvas — the painted graph, per-socket wiring and viewer images
├── inspect.py                   InspectViewer — the A/B raw-pixel inspector (fit/100%, channels, checker, readout)
├── nodes.py                     the painted node cells (typed ports, layout + hit testing)
├── panel.py                     FactsPanel and PropertiesPanel — source / composite facts and node editors
├── save_dialog.py               CompositorSaveDialog and the writer wrapper
└── worker.py                    EvaluationJob / EvaluationSignals — the widget-free window-owned job plumbing

tests/test_compositor.py         the legacy single-image core
tests/test_compositor_alpha.py   the shared premultiplied-alpha helpers (WP2 contract)
tests/test_compositor_colour.py  sRGB transfer, colour decoding, display-transform registry, save/display boundary
tests/test_compositor_typed.py   typed sockets, multi-port nodes, several viewers, migration
tests/test_compositor_window.py  the window, the canvas, the panels and the render-window buttons
tests/test_compositor_docs.py    the WP1–WP5 documentation checks (linear EXR / display wording, alpha contract, domains, WP4 migration notes, WP5 async/cache/switch/mute)
tests/test_compositor_domain.py  raster-domain policies and explicit-dimension coverage
tests/test_compositor_async.py   the snapshot job, cache, lazy Switch, mute evaluation and window worker/cache seams
tests/test_compositor_effects.py effect fragment schema, validation, extraction, application and built-in/file loaders
tests/test_compositor_inspect.py the display-transform selector and the inspect widget / readout / window integration
tests/test_compositor_editor.py canvas multi-selection gestures and the document batch move / remove APIs
```

The scene-linear EXR writer lives in the shared renderer module as `render/output.py::save_linear_image`; the
`render` package's existing display-referred `save_image` is unchanged for the render windows.

## Known limitations

* **No draft proxy preview** — every evaluation is full resolution; only the final display downscale is a proxy, and
  saving passes the raw active composite straight to the writer.
* **Cancellation granularity** — cancellation is cooperative and checked per node and per input pull, not inside C
  or SciPy calls, so a long native call finishes before the next cancellation check.
* **Effect boundaries are one-in/one-out** — an extractable selection needs exactly one incoming and one outgoing
  boundary link, and an effect splices into a single Image wire.
* **Protected nodes** — exactly one Input and at least one Output: the last Output cannot be deleted, and the
  protected nodes cannot be muted, extracted into an effect or copied by selection.
* **Undo is per graph** — the undo history lives in memory per graph and is not persisted; there is no undo across
  images (a recorded non-goal, alongside video input and a graph sidecar file).

## Phases

1. **Core** (`fractalchemy/compositor/`), **window + viewer** (`fractalchemy/ui/compositor/`), **button + polish** (the
   main Render Image window).
2. **Everywhere** — the Compositor button in the Animation, 3D and Fragments render windows; the toolbar and *Windows*
   menu entries; the quit / restore tests.
3. **Docs and review** — this document, the README section and the TASK_STATE entry.

Recorded non-goals: video input, a graph sidecar file, and undo history across images. Multiple inputs and viewers,
typed sockets and a broad node library (grading, filters, transforms, channels, keys, compositing, generators) are now
in. The save/display boundary is split: OpenEXR saves scene-linear float through `save_linear_image` (HDR preserved),
LDR preview and saves go through the display-transform registry (initial *Standard sRGB*), and the renderer's own
output remains display-referred and unchanged.

## Verification

The whole compositor suite runs offscreen and deterministically (no sleeps, no wall-clock waits; the fixture
leak guard asserts every window leaves no timers or worker threads behind):

```
QT_QPA_PLATFORM=offscreen pytest -q tests/test_compositor.py tests/test_compositor_typed.py tests/test_compositor_window.py tests/test_compositor_domain.py tests/test_compositor_alpha.py tests/test_compositor_colour.py tests/test_compositor_async.py tests/test_compositor_io.py tests/test_compositor_effects.py tests/test_compositor_inspect.py tests/test_compositor_editor.py tests/test_compositor_docs.py tests/test_final_render.py
```
