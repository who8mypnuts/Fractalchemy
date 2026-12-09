# The Compositor

The Compositor grades a rendered image with a Blender-style node graph. It is a non-modal tool window of the main
window (*Windows ▸ Compositor*, `Ctrl+Alt+1`, the toolbar button), and every render window has a **Compositor** button
that opens the file its last finished render wrote. It never re-runs a render and never touches the fractal: it only
reads an image from disk, grades it in linear light, and writes a new composite.

## The window

```
┌ Add ▾  Undo  Redo │ Refresh  Save… │ Close ───────────────────────────────┐
│                                                                           │
│        [Input] ────────────────► [Exposure] ───► [Output: the composite]   │  Source / Composite facts
│                                                                           │  (size, channels, colour space,
│                                                                           │   alpha mode, values, problems)
└───────────────────────────────────────────────────────────────────────────┘
```

* **Input** — one per graph, not deletable. Shows the source path and a *Browse…* picker (any format the renderer can
  write, EXR included). Re-pointing it re-keys the graph: a seen path restores its own graph, an unseen one starts fresh.
* **Grading nodes** — Exposure, Gamma, Contrast, Saturation, Blur. Parameters are sliders inside the node.
* **Output** — one per graph, not deletable. It shows the composite scaled to fit and is the save source.
* Double-click empty canvas or *Add ▾* adds a node; drag nodes to move them; drag from an output socket to an input
  socket to wire or rewire; right-click a node / link to duplicate or delete; Del / Backspace deletes the selection;
  an unwired Output shows nothing.

The canvas is a painted `QWidget` with explicit mouse handling (the same idiom as the timeline and triangle views),
backed by a pure-Python model — pan by dragging empty canvas, zoom with the wheel about the cursor.

### Undo

The in-memory undo history is per graph and is a stack of graph snapshots. A **gesture** is one step: a slider sweep or
a node drag is merged until the mouse is released (`begin_gesture` / `end_gesture` in the document); a menu action or a
discrete edit is one step. No-op edits record nothing. Undo history is never persisted.

## The data model

Every value in the pipeline is a **linear, straight-alpha `(H, W, 4)` float32 image**. Conversions happen only at the
edges:

| Edge | Conversion |
|---|---|
| Load an LDR file | display sRGB → linear (inverse sRGB curve); straight alpha kept |
| Load an EXR | already linear; `fractalchemy:colorspace` / `fractalchemy:alpha` are the authority; associated alpha is unpremultiplied |
| Display | linear → sRGB, quantised to 8-bit for the viewer only |
| Save | linear → display uint16, then the renderer's shared writer |

The graph itself (`CompositorGraph`) is plain Python: nodes with positions and parameters, links carrying the one image
type, validation (one input, one output, no dangling links, no cycles — a cycle is refused at `connect` time), and a
topological order for evaluation. Evaluation runs on the GUI thread after a short debounce
(`config.COMPOSITOR_EVAL_MS`); the linear result is cached. Only the viewer is downscaled; the working image stays at
full resolution (4K float RGBA is ≈ 256 MB — the compositor is honest about that).

### Node kinds

| kind | parameters | operation (linear float32) |
|---|---|---|
| `exposure` | `gain` 0.05–8, default 1 (log slider) | RGB × gain |
| `gamma` | `exponent` 0.2–5, default 1 | RGB ** (1 / exponent) |
| `contrast` | `amount` 0–3, default 1 | 0.5 + (RGB − 0.5) × amount (pivot 0.5, linear) |
| `saturation` | `amount` 0–3, default 1 | lum + (RGB − lum) × amount (Rec.709 luma) |
| `blur` | `radius` 0–25 px, default 0 | Gaussian blur in premultiplied space (transparent edges do not darken) |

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

*Save…* (`Ctrl+S`) opens a dialog (file, format, depth, encoding, transparent background) and then calls the shared
`render/output.py::save_image` — the same writer, formats and limits as every render. The composite is converted to
display-referred uint16 first; EXR output follows the writer's path (display → linear, premultiplied when transparent).
The grading recipe — the node list in order with its parameters, plus the source path — is embedded as plain text (PNG
text chunk, JPEG comment, TIFF description, EXR attribute / parameters block). Overwriting an existing file asks first,
as in the render windows.

## Persistence

Graphs live in `QSettings` under `compositor/graphs`:

```json
{"<source path>": {…graph…}, "": {…the default graph…}}
```

Every edit writes the current graph under its source path. The window geometry is stored under `compositor/geometry`.
The graph is not a file, not a sidecar, and does not count as "saving" in the File sense; undo history is not stored.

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
├── nodes.py                     NODE_KINDS, ParamSpec, the numpy processors
├── graph.py                     GraphNode, Link, CompositorGraph
├── evaluate.py                  evaluate, linear_to_srgb, to_display_uint16, recipe
├── document.py                  CompositorDocument — edits, gesture undo, listeners
└── io.py                        to/from dict and QSettings persistence

fractalchemy/ui/compositor/      the Qt window
├── __init__.py
├── window.py                    CompositorWindow (toolbar, canvas, facts, status)
├── canvas.py                    GraphCanvas — the painted graph
├── nodes.py                     the painted node cells (layout + hit testing)
├── panel.py                     FactsPanel — source and composite facts, the path picker
└── save_dialog.py               CompositorSaveDialog and the writer wrapper

tests/test_compositor.py         the core
tests/test_compositor_window.py  the window, the canvas and the render-window buttons
```

## Phases

1. **Core** (`fractalchemy/compositor/`), **window + viewer** (`fractalchemy/ui/compositor/`), **button + polish** (the
   main Render Image window).
2. **Everywhere** — the Compositor button in the Animation, 3D and Fragments render windows; the toolbar and *Windows*
   menu entries; the quit / restore tests.
3. **Docs and review** — this document, the README section and the TASK_STATE entry.

Recorded non-goals: video input, multiple inputs / viewers, other grading nodes (levels, sharpen, denoise, alpha), a
graph sidecar file, and undo history across images. A dedicated `linear=True` save option is a candidate improvement;
the compositor deliberately reuses the renderer's display-referred writer.
