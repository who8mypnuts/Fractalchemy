"""The Compositor window: a Blender-style node graph over a rendered image.

A tool window of the main window (closing hides it).  It is handed only the **path** of a render; the
image is always re-read from disk (on open and on Refresh), so the compositor never carries a render's
array.  The graph persists in QSettings keyed by that path; changing the path keeps the current node
setup and stores it under the new path.  Editing re-evaluates on a window-owned worker thread after a short
debounce (`config.COMPOSITOR_EVAL_MS`); the viewer shows the composite scaled to fit.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt, QTimer, QThreadPool
from PySide6.QtGui import QAction, QCloseEvent, QCursor, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QInputDialog, QMainWindow, QMenu,
                               QMessageBox, QSpinBox, QSplitter, QStatusBar, QToolBar, QToolButton, QVBoxLayout,
                               QWidget)

from ... import config
from ...compositor.cache import NodeCache
from ...compositor.colour import DEFAULT_DISPLAY_TRANSFORM_ID, display_transform_ids, display_transform_label
from ...compositor.diagnostics import EvaluationDiagnostic, format_diagnostic
from ...compositor.document import CompositorDocument
from ...compositor.effects import (EffectFragment, builtin_effects, ensure_effect_extension, extract_effect,
                                   load_effect_file, save_effect_file)
from ...compositor.evaluate import EvaluationResult, evaluate_job, recipe, to_display_rgba8
from ...compositor.graph import CompositorGraph
from ...compositor.images import ImageLoadError, LoadedImage, load_image
from ...compositor.io import (delete_preset, export_graph, import_graph, load_display_transform, load_graph,
                              load_presets, read_embedded_graph, save_display_transform, save_graph, save_preset)
from ...render.output import FORMATS, SaveOptions, format_for_path
from ...widgets.icons import render_icon
from ...widgets.images import rgba_to_qimage
from ...widgets.theming import on_theme_changed
from ...widgets.windows import bring_to_front
from .add_menu import AddNodeMenu
from .canvas import GraphCanvas
from .inspect import InspectViewer
from .panel import FactsPanel, PropertiesPanel
from .save_dialog import CompositorSaveDialog, save_composite
from .worker import EvaluationJob, EvaluationSignals

WINDOW_TITLE = "Compositor"
SETTINGS_GROUP = "compositor"
GEOMETRY_KEY = f"{SETTINGS_GROUP}/geometry"
GRAPH_FILTER = "Compositor graph (*.fcomp.json)"
EFFECT_FILTER = "Effect files (*.fxe.json)"
RECOVER_FILTER = "Compositor images (*.png *.exr *.svg)"
IMAGE_FILTER = ";;".join([f"{f.label} (*{' *'.join(f.extensions)})" for f in FORMATS if f.key != "svg"]
                         + ["All images (*.png *.tif *.tiff *.jpg *.jpeg *.bmp *.webp *.exr)"])


class _InspectDialog(QDialog):
    """A floating, non-modal inspect dialog; hiding it (close included) unchecks the owning action."""

    def __init__(self, window: CompositorWindow):
        """Args:
            window: The owning compositor window (the dialog's parent).
        """
        super().__init__(window)
        self._window = window
        self.setWindowTitle("Inspect Viewer")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.Window)
        layout = QVBoxLayout(self)
        self.viewer = InspectViewer(self)
        layout.addWidget(self.viewer)
        self.resize(640, 480)

    def hideEvent(self, event) -> None:
        self._window.inspect_action.setChecked(False)
        super().hideEvent(event)


class CompositorWindow(QMainWindow):
    """The compositing window (see the module docstring)."""

    def __init__(self, parent: QWidget | None = None, settings: QSettings | None = None):
        """Args:
            parent: Owning window; when given this becomes a child top-level window that hides on close.
            settings: Where the graphs and window geometry persist.
        """
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowIcon(render_icon())
        self._settings = settings if settings is not None else QSettings()
        self._source_path = ""
        self._source_error = ""
        self._last_saved: Path | None = None
        self._save_format = None
        self._save_options: SaveOptions | None = None
        self._status_after_evaluation: str | None = None
        self._display_transform = DEFAULT_DISPLAY_TRANSFORM_ID
        self.inspect_dialog = None                       # the floating inspect dialog, created on first show
        self.inspect_viewer = None                       # its InspectViewer child; None until first show
        self._add_world = QPointF()
        self._active_viewer_id: str | None = None
        self.image: LoadedImage | None = None
        self.composite = None
        self._composites: dict = {}                        # the last evaluated image of every Output
        self.diagnostics: list[EvaluationDiagnostic] = []
        self.failed_nodes: set[str] = set()
        self._frame = 0                                 # session state; Time nodes add it to their stored offset
        self._evaluation_done = True                   # no evaluation pending at construction
        self._evaluation_generation = 0                # monotonic token; every request advances it
        self._closing = False                          # set once a close/hide cleanup has cancelled jobs
        self._source_token = 0                         # source identity for cache fingerprints
        self.cache = NodeCache(config.COMPOSITOR_CACHE_BYTES)  # session cache owned by this window
        self._job_runner = evaluate_job                # the default job, invoked off the GUI thread
        self.document = CompositorDocument(CompositorGraph.default())
        self._seen_graph_replace_count = self.document.graph_replace_count
        self.canvas = GraphCanvas(self.document, self)
        self.panel = FactsPanel(self)
        self.properties = PropertiesPanel(self)
        self._timer = QTimer(self, singleShot=True, interval=config.COMPOSITOR_EVAL_MS)
        self._timer.timeout.connect(self._evaluate)
        self._worker_pool = QThreadPool(self)
        self._worker_pool.setMaxThreadCount(1)
        self._evaluation_signals = EvaluationSignals(self)
        self._evaluation_signals.finished.connect(self._on_job_finished)
        self._build_actions()
        self._build_layout()
        self.setStatusBar(QStatusBar(self))
        self.document.add_listener(self._on_changed)
        self._connect()
        self._load_settings()
        on_theme_changed(self, self._recolour)
        self._refresh_actions()

    # --- construction -----------------------------------------------------------------------------------------
    def _build_actions(self) -> None:
        self.add_menu = AddNodeMenu(self)
        self.add_menu.chosen.connect(self._add_chosen)
        self.add_button = QToolButton(self)
        self.add_button.setText("Add ▾")
        self.add_button.setToolTip("Add a node (Shift+A)")
        self.add_button.clicked.connect(lambda _checked=False: self._start_add())

        self.preset_menu = QMenu(self)
        self.preset_menu.aboutToShow.connect(self._fill_preset_menu)
        self.preset_button = QToolButton(self)
        self.preset_button.setText("Preset ▾")
        self.preset_button.setToolTip("Save the current node setup, or reuse a saved one")
        self.preset_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.preset_button.setMenu(self.preset_menu)

        self.frame_spin = QSpinBox(self)
        self.frame_spin.setToolTip("Evaluation frame")
        self.frame_spin.setMinimum(0)
        self.frame_spin.setMaximum(config.COMPOSITOR_FRAME_MAX)
        self.frame_spin.setSingleStep(1)
        self.frame_spin.setValue(0)
        self.frame_spin.valueChanged.connect(self.set_frame)

        self.add_viewer_action = QAction("Add Viewer", self)
        self.add_viewer_action.setToolTip("Add another Output node showing the selected node")
        self.add_viewer_action.triggered.connect(self.add_viewer)

        self.add_action = QAction("Add node…", self)
        self.add_action.setShortcut(QKeySequence("Shift+A"))
        self.add_action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.add_action.triggered.connect(self._add_under_cursor)
        self.canvas.addAction(self.add_action)                       # the canvas itself only: a field keeps its keys

        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self._undo)
        self.redo_action = QAction("Redo", self)
        self.redo_action.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        self.redo_action.triggered.connect(self._redo)
        self.refresh_action = QAction("Refresh", self)
        self.refresh_action.setToolTip("Re-read the source file from disk and re-evaluate (Ctrl+R)")
        self.refresh_action.setShortcut(QKeySequence("Ctrl+R"))
        self.refresh_action.triggered.connect(self.refresh)
        self.save_action = QAction("Save", self)
        self.save_action.setToolTip("Save the composite; the first time asks where (Ctrl+S)")
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(self.save)
        self.save_as_action = QAction("Save As…", self)
        self.save_as_action.setToolTip("Save the composite under a new name or format (Ctrl+Shift+S)")
        self.save_as_action.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.save_as_action.triggered.connect(self.save_as)
        self.close_action = QAction("Close", self)
        self.close_action.triggered.connect(self.close)

        self.mute_selected_action = QAction("Unmute", self)
        self.mute_selected_action.setToolTip("Mute or unmute the selected nodes (M)")
        self.mute_selected_action.triggered.connect(self.canvas.mute_selection)
        self.edit_menu = self.menuBar().addMenu("Edit")
        self.edit_menu.addAction(self.mute_selected_action)

        self.export_graph_action = QAction("Export Graph…", self)
        self.export_graph_action.triggered.connect(self._export_graph)
        self.import_graph_action = QAction("Import Graph…", self)
        self.import_graph_action.triggered.connect(self._import_graph)
        self.recover_graph_action = QAction("Recover Graph from Image…", self)
        self.recover_graph_action.triggered.connect(self._recover_graph)
        self.save_selection_effect_action = QAction("Save Selection as Effect…", self)
        self.save_selection_effect_action.setToolTip("Save the selected nodes as a reusable effect file")
        self.save_selection_effect_action.triggered.connect(self.save_selection_as_effect)
        self.graph_menu = self.menuBar().addMenu("Graph")
        self.graph_menu.addAction(self.export_graph_action)
        self.graph_menu.addAction(self.import_graph_action)
        self.graph_menu.addAction(self.recover_graph_action)
        self.graph_menu.addAction(self.save_selection_effect_action)

        self._builtin_effects = tuple(builtin_effects())
        self.effects_menu = self.menuBar().addMenu("Effects")
        self._effect_actions: list[QAction] = []
        for fragment in self._builtin_effects:
            action = QAction(fragment.title, self)
            action.setData(fragment.name)
            action.triggered.connect(lambda _checked=False, chosen=fragment:
                                     self.apply_effect_fragment(chosen))
            self.effects_menu.addAction(action)
            self._effect_actions.append(action)
        self.effects_menu.addSeparator()
        self.import_effect_action = QAction("Import Effect…", self)
        self.import_effect_action.triggered.connect(self._import_effect)
        self.effects_menu.addAction(self.import_effect_action)

        self.inspect_action = QAction("Inspect Viewer", self)
        self.inspect_action.setCheckable(True)
        self.inspect_action.setToolTip("Inspect raw source/output pixels in a floating viewer")
        self.inspect_action.triggered.connect(self._toggle_inspect_viewer)
        self.view_menu = self.menuBar().addMenu("View")
        self.view_menu.addAction(self.inspect_action)

        self.toolbar = QToolBar("Compositor", self)
        self.toolbar.setMovable(False)
        self.toolbar.addWidget(self.add_button)
        self.toolbar.addWidget(self.preset_button)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(self.frame_spin)
        self.toolbar.addSeparator()
        self.display_transform_combo = QComboBox(self)
        self.display_transform_combo.setObjectName("display_transform_combo")
        self.display_transform_combo.setToolTip("Display transform for the preview and display-referred saves")
        for transform_id in display_transform_ids():
            self.display_transform_combo.addItem(display_transform_label(transform_id), transform_id)
        self.display_transform_combo.currentIndexChanged.connect(self._on_display_transform_changed)
        self.toolbar.addWidget(self.display_transform_combo)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.add_viewer_action)
        self.toolbar.addSeparator()
        for action in (self.undo_action, self.redo_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()
        for action in (self.refresh_action, self.save_action, self.save_as_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.close_action)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)

    def _build_layout(self) -> None:
        sidebar = QSplitter(Qt.Orientation.Vertical, self)
        sidebar.addWidget(self.panel)
        sidebar.addWidget(self.properties)
        sidebar.setStretchFactor(0, 0)
        sidebar.setStretchFactor(1, 1)
        sidebar.setSizes([260, 420])
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(self.canvas)
        splitter.addWidget(sidebar)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([820, 340])
        self.setCentralWidget(splitter)
        self.resize(1180, 760)

    def _connect(self) -> None:
        self.canvas.add_requested.connect(self._start_add)
        self.canvas.browse_requested.connect(self._browse)
        self.canvas.status.connect(lambda message: self.statusBar().showMessage(message, 6000))
        self.canvas.save_selection_effect_requested.connect(self.save_selection_as_effect)
        self.canvas.selection_changed.connect(self._on_selection_changed)
        self.canvas.effect_requested.connect(self.apply_effect_fragment)
        self.canvas.import_effect_requested.connect(self._import_effect)
        self.panel.browse_requested.connect(self._browse)
        self.panel.path_changed.connect(self._set_source_path)
        self.properties.changed.connect(self._on_property_changed)
        self.properties.browse_requested.connect(self._browse_read_image)

    def _load_settings(self) -> None:
        try:
            geometry = self._settings.value(GEOMETRY_KEY)
            if geometry is not None:
                self.restoreGeometry(geometry)
        except (TypeError, ValueError):
            pass
        self._display_transform = load_display_transform(self._settings)
        self._sync_display_transform_combo()

    # --- display transform ----------------------------------------------------------------------------------------
    @property
    def display_transform(self) -> str:
        """The display transform id used for the canvas preview and for saving display-referred formats."""
        return self._display_transform

    def set_display_transform(self, transform_id: str) -> None:
        """Use `transform_id` for the preview and display-referred saves; an unknown id falls back to sRGB.

        The raw composites are unchanged, so the viewers are re-converted for the new curve without
        re-evaluating the graph; the choice is persisted through the shared helper and the inspect
        viewer (when present) follows.
        """
        resolved = transform_id if transform_id in display_transform_ids() else DEFAULT_DISPLAY_TRANSFORM_ID
        self._display_transform = resolved
        self._sync_display_transform_combo()
        save_display_transform(self._settings, resolved)
        if self.inspect_viewer is not None:
            self.inspect_viewer.set_display_transform(resolved)
        self._repaint_previews()

    def _sync_display_transform_combo(self) -> None:
        """Point the combo at the active transform without bouncing the change back through the setter."""
        combo = self.display_transform_combo
        index = combo.findData(self._display_transform)
        if index >= 0 and combo.currentIndex() != index:
            combo.blockSignals(True)
            try:
                combo.setCurrentIndex(index)
            finally:
                combo.blockSignals(False)

    def _on_display_transform_changed(self, index: int) -> None:
        """The combo delegates to `set_display_transform`; the item data carries the transform id."""
        transform_id = self.display_transform_combo.itemData(index)
        if transform_id is not None:
            self.set_display_transform(transform_id)

    # --- inspect viewer ---------------------------------------------------------------------------------------------
    def show_inspect_viewer(self) -> None:
        """Create (on first use), update, show and raise the floating inspect dialog; check the action."""
        if self.inspect_dialog is None:
            self.inspect_dialog = _InspectDialog(self)
            self.inspect_viewer = self.inspect_dialog.viewer
        self._update_inspect_viewer()
        self.inspect_dialog.show()
        self.inspect_dialog.raise_()
        self.inspect_action.setChecked(True)

    def hide_inspect_viewer(self) -> None:
        """Hide the inspect dialog (the viewer is kept for the next show) and uncheck the action."""
        if self.inspect_dialog is not None:
            self.inspect_dialog.hide()
        self.inspect_action.setChecked(False)

    def _toggle_inspect_viewer(self) -> None:
        """The Inspect Viewer action: show or hide the floating dialog."""
        if self.inspect_dialog is not None and self.inspect_dialog.isVisible():
            self.hide_inspect_viewer()
        else:
            self.show_inspect_viewer()

    def _update_inspect_viewer(self) -> None:
        """Push the stored raw arrays and the current transform into the inspect viewer; never evaluates."""
        viewer = self.inspect_viewer
        if viewer is None:
            return
        source = self.image.pixels if self.image is not None else None
        active = self.active_viewer()
        output = self._composites.get(active.id) if active is not None else None
        viewer.set_images(source=source, output=output)
        viewer.set_display_transform(self._display_transform)

    def _close_inspect_dialog(self) -> None:
        """Hide and close the inspect dialog so no orphan top-level window survives the compositor."""
        if self.inspect_dialog is not None:
            self.inspect_dialog.hide()
            self.inspect_dialog.close()

    def _undo(self) -> None:
        """Undo one graph step and refresh the inspect viewer from the stored raw arrays."""
        self.document.undo()
        self._update_inspect_viewer()

    def _redo(self) -> None:
        """Redo one graph step and refresh the inspect viewer from the stored raw arrays."""
        self.document.redo()
        self._update_inspect_viewer()

    def _repaint_previews(self) -> None:
        """Re-convert every cached composite through the current display transform and repaint the viewers."""
        for viewer in self.document.graph.viewer_nodes():
            image = self._composites.get(viewer.id)
            self.canvas.set_viewer_image(None if image is None else rgba_to_qimage(to_display_rgba8(image, self._display_transform)),
                                         viewer.id)

    # --- frame (session state, never persisted) ---------------------------------------------------------------------
    @property
    def frame(self) -> int:
        """The current evaluation frame: Time nodes emit it plus their stored offset."""
        return self._frame

    def set_frame(self, frame: int) -> None:
        """Set the evaluation frame and schedule a re-evaluation; session-only, never persisted."""
        frame = max(0, min(config.COMPOSITOR_FRAME_MAX, int(frame)))
        if frame == self._frame:
            return
        self._frame = frame
        self._set_frame_spin(frame)
        self._schedule_evaluation()

    def _set_frame_spin(self, frame: int) -> None:
        """Mirror `frame` into the spin box without bouncing the change back through `set_frame`."""
        if self.frame_spin.value() == frame:
            return
        self.frame_spin.blockSignals(True)
        try:
            self.frame_spin.setValue(frame)
        finally:
            self.frame_spin.blockSignals(False)

    def _reset_frame(self) -> None:
        """Reset the session frame to 0 (a new source starts at frame 0) without scheduling an evaluation."""
        self._frame = 0
        self._set_frame_spin(0)

    def _schedule_evaluation(self) -> None:
        """Request a debounced evaluation — the single path every evaluation request takes.

        Each request advances the generation token, so any job already running for an older token is
        cancelled and its result will be ignored when it finally arrives.
        """
        self._evaluation_generation += 1
        self._evaluation_done = False
        self._timer.start()

    # --- source -----------------------------------------------------------------------------------------------
    def open_with_path(self, path: str | Path, keep_graph: bool | None = None) -> None:
        """Open the compositor on `path`.

        Changing the source of an already-open compositor keeps the current node setup
        (`keep_graph=None` means that); the setup is then stored under the new path too, but the
        undo/redo history is cleared — edits made on the old source cannot be restored here (WP4-6).
        The first open of a path restores its stored graph (or a fresh one); `keep_graph=False`
        forces that.  A different source path also resets the session frame to 0 before the
        evaluation below; a same-path refresh keeps the current frame.
        """
        path = str(Path(path))
        if path != self._source_path:
            self._last_saved = None                          # a new image asks for its own destination
            self._save_format = None
            self._save_options = None
            self._reset_frame()                              # a new source starts at frame 0
        if self._source_path and self._source_path != path:
            self._persist()
        if keep_graph is None:
            keep_graph = bool(self._source_path)
        if keep_graph:
            self.document.set_source_path(path)              # the same graph stays; its history is cleared (WP4-6)
        else:
            self.canvas.clear_collapsed()
            self.document.set_graph(self._load_graph(path), path)
        self._source_path = path
        self.canvas.set_path(path)
        self.panel.set_path(path)
        self._active_viewer_id = None
        self._read_source()
        self._persist()

    def open_with_source(self, source: str | Path) -> None:
        """Alias for `open_with_path` (the render windows' hand-off)."""
        self.open_with_path(source)

    def _load_graph(self, path: str) -> CompositorGraph:
        return load_graph(self._settings, path)

    def _persist(self) -> None:
        """Store the current graph under the current source path (every edit, like render settings)."""
        save_graph(self._settings, self.document.source_path, self.document.graph)

    def _read_source(self) -> None:
        """(Re-)read the source file from disk and request a fresh evaluation."""
        self._source_token += 1
        if self.cache is not None:
            self.cache.clear()
        self._schedule_evaluation()
        self.canvas.clear_viewer_images()
        self._composites = {}
        self.diagnostics = []
        self.failed_nodes = set()
        self._source_error = ""
        try:
            self.image = load_image(self._source_path)
        except (ImageLoadError, OSError, ValueError) as exc:
            self.image = None
            self._source_error = f"Source missing or unreadable: {exc}"
        self._show_facts()
        self._update_inspect_viewer()

    def refresh(self) -> None:
        """Re-read the source and re-evaluate (the toolbar / Ctrl+R)."""
        if not self._source_path:
            self.statusBar().showMessage("No source image — use Browse…", 5000)
            return
        self._read_source()
        self.statusBar().showMessage(f"Re-read {Path(self._source_path).name}", 4000)

    def _set_source_path(self, path: str) -> None:
        if not path:
            return
        self.open_with_path(path)

    def _browse(self) -> None:
        start = self._source_path or str(Path.home())
        chosen, _selected = QFileDialog.getOpenFileName(self, "Open an image in the compositor", start, IMAGE_FILTER)
        if chosen:
            self.open_with_path(chosen)

    # --- evaluation -------------------------------------------------------------------------------------------
    def _on_changed(self) -> None:
        if self.document.graph_replace_count != self._seen_graph_replace_count:
            self._seen_graph_replace_count = self.document.graph_replace_count
            if self.cache is not None:
                self.cache.clear()
        self._persist()
        node = self.document.graph.nodes.get(self.canvas.selected) if self.canvas.selected else None
        self.properties.set_node(node)
        self._refresh_actions()
        self.statusBar().showMessage("Evaluating…")
        self._schedule_evaluation()

    def evaluate_sync(self) -> bool:
        """Deterministic test seam: request an evaluation and block until the newest result is applied."""
        self._schedule_evaluation()
        return self.wait_for_evaluation()

    def wait_for_evaluation(self, timeout: float = 5.0) -> bool:
        """Deterministic test seam: run any pending debounced evaluation and wait for it to finish.

        Processes events until the evaluation timer is idle and the latest evaluation has completed,
        returning whether that state was reached within `timeout` seconds.
        """
        app = QApplication.instance()
        if app is None:
            return not self._timer.isActive() and self._evaluation_done
        deadline = time.monotonic() + max(0.0, float(timeout))
        while (self._timer.isActive() or not self._evaluation_done) and not self._closing:
            app.processEvents()
            if time.monotonic() > deadline:
                return False
        return not self._timer.isActive() and self._evaluation_done

    def _evaluate(self) -> None:
        """The debounce timer's slot: start the newest snapshot job on the window-owned pool."""
        self._start_job(self._evaluation_generation)

    def _start_job(self, generation: int) -> None:
        """Snapshot the graph/source and submit one isolated evaluation job to the window pool."""
        self._evaluation_done = False
        graph = self.document.graph.copy()
        self.panel.set_problems(self.document.graph.validate())
        if self.image is None:
            self._apply_result(
                EvaluationResult(images={}, diagnostics=[], failed_nodes=frozenset(), graph=graph,
                                 source_token=self._source_token, frame=self._frame, completed=True,
                                 cancelled=False),
                generation)
            return
        job = EvaluationJob(
            self._job_runner,
            graph,
            self.image.pixels,
            source_path=self._source_path,
            frame=self._frame,
            cache=self.cache,
            source_token=self._source_token,
            generation=generation,
            signals=self._evaluation_signals,
            cancel=lambda: generation != self._evaluation_generation or self._closing,
        )
        self._worker_pool.start(job)

    def _on_job_finished(self, result, generation: int) -> None:
        """The signal-bridge slot: apply the worker result on the GUI thread unless it is stale."""
        self._apply_result(result, generation)

    def _apply_result(self, result, generation: int) -> bool:
        """Apply one evaluation result, ignoring results from superseded generations."""
        if generation != self._evaluation_generation or self._closing:
            return False
        self._evaluation_done = True
        if result.cancelled:
            return True
        graph = result.graph
        viewers = graph.viewer_nodes()
        self.canvas.prune_viewer_images({viewer.id for viewer in viewers})
        for viewer in viewers:
            image = result.images.get(viewer.id)
            self.canvas.set_viewer_image(
                None if image is None else rgba_to_qimage(to_display_rgba8(image, self._display_transform)),
                viewer.id)
        self.diagnostics = list(result.diagnostics)
        self.failed_nodes = set(result.failed_nodes)
        if result.completed or result.images:
            self._composites = result.images
            node = graph.nodes.get(self._active_viewer_id) if self._active_viewer_id else None
            active = node if node is not None and node.kind == "viewer" else graph.viewer_node()
            self.composite = result.images.get(active.id) if active is not None else None
        self._show_facts()
        self._refresh_actions()
        self._refresh_status()
        self._update_inspect_viewer()
        return True

    def _cleanup_evaluation(self) -> None:
        """Stop the debounce timer, cancel pending jobs, join the owned pool and release the cache."""
        self._timer.stop()
        self._evaluation_generation += 1
        self._evaluation_done = True
        self._worker_pool.waitForDone(5000)
        self.cache = None

    def _refresh_status(self) -> None:
        """The status-bar line: diagnostics first, then the active Output's dimensions."""
        if self._status_after_evaluation is not None:
            self.statusBar().showMessage(self._status_after_evaluation, 6000)
            self._status_after_evaluation = None
            return
        messages = [format_diagnostic(item, include_detail=False) for item in self.diagnostics
                    if item.severity in ("error", "warning")]
        if messages:
            noun = "diagnostic" if len(messages) == 1 else "diagnostics"
            self.statusBar().showMessage(f"{len(messages)} {noun} — " + "; ".join(messages), 8000)
        elif self.composite is not None:
            height, width = self.composite.shape[:2]
            self.statusBar().showMessage(f"Composite {width} × {height}", 4000)
        else:
            self.statusBar().clearMessage()

    def active_viewer(self):
        """The Output node whose composite is shown and saved."""
        graph = self.document.graph
        node = graph.nodes.get(self._active_viewer_id) if self._active_viewer_id else None
        if node is not None and node.kind == "viewer":
            return node
        return graph.viewer_node()

    def _on_selection_changed(self, node_id) -> None:
        graph = self.document.graph
        node = graph.nodes.get(node_id) if node_id else None
        if node is not None and node.kind == "viewer":
            self._active_viewer_id = node.id
            self.composite = self._composites.get(node.id)    # Save follows the Output you selected
            self._show_facts()
            self._refresh_status()                            # the status names the newly active Output too
        self.properties.set_node(node)
        self._refresh_actions()
        self._update_inspect_viewer()

    def _on_property_changed(self, node_id: str, name: str, value) -> None:
        """Apply one panel edit as a single undo step."""
        self.document.begin_gesture()
        try:
            self.document.set_param(node_id, name, value)
        finally:
            self.document.end_gesture()

    def _browse_read_image(self, node_id: str, name: str) -> None:
        """Pick a file for a Read Image node's path parameter."""
        start = self._source_path or str(Path.home())
        chosen, _selected = QFileDialog.getOpenFileName(self, "Open an image", start, IMAGE_FILTER)
        if chosen:
            self._on_property_changed(node_id, name, chosen)

    def add_viewer(self) -> None:
        """Add another Output node, fed by the selected node (or left unwired)."""
        graph = self.document.graph
        viewers = graph.viewer_nodes()
        x = max((node.x for node in viewers), default=480.0)
        y = max((node.y for node in viewers), default=100.0) + 270.0
        source_id = self.canvas.selected
        source = graph.nodes.get(source_id) if source_id else None
        node = self.document.add_viewer(x, y)
        if source is not None and source.outputs:
            try:
                self.document.connect(source.id, node.id)
            except ValueError as exc:
                self.statusBar().showMessage(str(exc), 5000)
        else:
            self.statusBar().showMessage("Added an unwired Output — select a node to feed it", 5000)
        self._active_viewer_id = node.id
        self.canvas.select(node.id)
        self._schedule_evaluation()

    def _show_facts(self) -> None:
        self.panel.set_source(self.image, self._source_error, self._source_path)
        viewers = self.document.graph.viewer_nodes()
        active = self.active_viewer()
        label = active.title if active is not None else ""
        if self.image is None:
            self.panel.set_composite("", self._source_error or "No source image")
        elif self.composite is None:
            self.panel.set_composite("", "The Output node has no input.")
        else:
            height, width = self.composite.shape[:2]
            self.panel.set_composite(f"{width} × {height}", viewers=len(viewers), active=label, frame=self._frame)
        self.panel.set_problems(self.document.graph.validate())
        self.panel.set_diagnostics(self.diagnostics)
        self.properties.set_diagnostics(self.diagnostics)

    def _refresh_actions(self) -> None:
        self.undo_action.setEnabled(self.document.can_undo)
        self.redo_action.setEnabled(self.document.can_redo)
        self.save_action.setEnabled(self.composite is not None)
        self.save_as_action.setEnabled(self.composite is not None)
        has_link = self.canvas.selected_link is not None
        for action in self._effect_actions:
            action.setEnabled(has_link)
        self.import_effect_action.setEnabled(has_link)
        self.mute_selected_action.setEnabled(self.canvas.can_mute_selection())
        self.mute_selected_action.setText(self.canvas.mute_action_label())
        self.save_selection_effect_action.setEnabled(bool(self.canvas.selected_ids()))
        self.setWindowTitle(f"{WINDOW_TITLE} — {Path(self._source_path).name}" if self._source_path else WINDOW_TITLE)

    def _recolour(self, _theme=None) -> None:
        """A new theme: the facts are HTML (they name status colours) and the canvas paints its own colours."""
        self._show_facts()
        self.canvas.update()

    # --- actions ----------------------------------------------------------------------------------------------
    def _start_add(self, world: QPointF | None = None, global_pos: QPoint | None = None) -> None:
        """Open the searchable add popup at `global_pos`; the chosen node lands at `world`."""
        if world is None:
            world = self.canvas.view_center_world()
        if global_pos is None:
            global_pos = self.canvas.mapToGlobal(self.canvas.world_to_screen(world).toPoint())
        self._add_world = QPointF(world)
        self.add_menu.open_at(global_pos)

    def _add_under_cursor(self) -> None:
        """`Shift+A`: add under the pointer when it is over the canvas, else at the view centre."""
        cursor = QCursor.pos()
        local = self.canvas.mapFromGlobal(cursor)
        if self.canvas.rect().contains(local):
            self._start_add(self.canvas.screen_to_world(QPointF(local)), cursor)
        else:
            self._start_add()

    def _add_chosen(self, kind: str) -> None:
        if self.canvas.add_node_at(kind, self._add_world) is None:
            self.statusBar().showMessage("Could not add the node there", 4000)

    # --- presets ----------------------------------------------------------------------------------------------
    def _fill_preset_menu(self) -> None:
        """Rebuild the Preset menu just before it opens."""
        self.preset_menu.clear()
        save = self.preset_menu.addAction("Save Preset…")
        save.triggered.connect(self._save_preset)
        presets = load_presets(self._settings)
        self.preset_menu.addSeparator()
        if not presets:
            empty = self.preset_menu.addAction("No saved presets")
            empty.setEnabled(False)
            return
        for name in sorted(presets, key=str.casefold):
            action = self.preset_menu.addAction(name)
            action.triggered.connect(lambda _checked=False, chosen=name: self._load_preset(chosen))
        self.preset_menu.addSeparator()
        delete = self.preset_menu.addAction("Delete Preset…")
        delete.triggered.connect(self._delete_preset)

    def _save_preset(self) -> None:
        """Name the current node setup and store it for reuse."""
        presets = load_presets(self._settings)
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:", text=f"Preset {len(presets) + 1}")
        name = name.strip()
        if not ok or not name:
            return
        if name in presets:
            answer = QMessageBox.question(self, "Save preset", f"Replace the preset {name!r}?",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        save_preset(self._settings, name, self.document.graph)
        self.statusBar().showMessage(f"Saved preset {name}", 5000)

    def _load_preset(self, name: str) -> None:
        """Replace the graph with a saved node setup (one undo step)."""
        graph = load_presets(self._settings).get(name)
        if graph is None:
            self.statusBar().showMessage(f"Preset {name!r} no longer exists", 4000)
            return
        self._timer.stop()
        self.canvas.clear_selection()
        self.canvas.clear_collapsed()
        self.canvas.clear_viewer_images()
        self._active_viewer_id = None
        self._composites = {}
        self.composite = None
        self.diagnostics = []
        self.failed_nodes = set()
        self.panel.set_diagnostics([])
        self.properties.set_diagnostics([])
        self.properties.set_node(None)
        if self.document.replace_graph(graph):
            self.statusBar().showMessage(f"Loaded preset {name}", 5000)

    # --- effects (.fxe.json) ----------------------------------------------------------------------------------
    def apply_effect_fragment(self, fragment: EffectFragment) -> list[str] | None:
        """Splice `fragment` into the selected wire as one undo step and select the inserted nodes."""
        link = self.canvas.selected_link
        if link is None:
            self.statusBar().showMessage("Select a wire to apply an effect", 6000)
            return None
        try:
            inserted = self.document.apply_effect(link, fragment)
        except ValueError as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not apply the effect:\n{exc}")
            self.statusBar().showMessage(f"Apply effect failed: {exc}", 8000)
            return None
        self.canvas.set_selection(inserted)
        message = f"Applied {fragment.title or fragment.name}"
        self._status_after_evaluation = message
        self.statusBar().showMessage(message, 6000)
        return inserted

    def _import_effect(self) -> None:
        """Load a validated effect file and apply it to the selected wire."""
        chosen, _selected = QFileDialog.getOpenFileName(self, "Import Effect", "", EFFECT_FILTER)
        if not chosen:
            return
        try:
            fragment = load_effect_file(chosen)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not load the effect:\n{exc}")
            self.statusBar().showMessage(f"Import effect failed: {exc}", 8000)
            return
        self.apply_effect_fragment(fragment)

    def save_selection_as_effect(self) -> None:
        """Save the selected nodes as a reusable `.fxe.json` effect file; the graph never changes.

        The selection is extracted and validated before any dialog opens, so an invalid selection
        (protected nodes, disconnected nodes, bad boundaries) warns once and stops.  Cancelling the
        name or the save path is a silent no-op; a successful save writes only the chosen file and
        records no undo or evaluation.
        """
        ids = self.canvas.selected_ids()
        if not ids:
            self.statusBar().showMessage("Select one or more nodes", 6000)
            return
        try:
            fragment = extract_effect(self.document.graph, ids, name="effect")
        except ValueError as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not save the selection as an effect:\n{exc}")
            self.statusBar().showMessage(f"Save selection failed: {exc}", 8000)
            return
        name, ok = QInputDialog.getText(self, "Effect name", "Effect name:", text="Effect")
        if not ok:
            return
        name = name.strip()
        if not name:
            return
        fragment.name = fragment.title = name
        problems = fragment.validate()
        if problems:
            joined = "; ".join(problems)
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not save the selection as an effect:\n{joined}")
            self.statusBar().showMessage(f"Save selection failed: {joined}", 8000)
            return
        chosen, _selected = QFileDialog.getSaveFileName(self, "Save Selection as Effect", "", EFFECT_FILTER)
        if not chosen:
            return
        target = ensure_effect_extension(chosen)
        try:
            save_effect_file(target, fragment)
        except OSError as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not save the effect:\n{exc}")
            self.statusBar().showMessage(f"Save effect failed: {exc}", 8000)
            return
        self.statusBar().showMessage(f"Saved effect {target.name}", 6000)

    # --- graph files (.fcomp.json) ----------------------------------------------------------------------------
    def _export_graph(self) -> None:
        """Write the current graph as a `.fcomp.json` file (appending the extension when absent)."""
        chosen, _selected = QFileDialog.getSaveFileName(self, "Export Graph", "", GRAPH_FILTER)
        if not chosen:
            return
        path = Path(chosen)
        if not str(path).endswith(".fcomp.json"):
            path = Path(f"{path}.fcomp.json")
        try:
            export_graph(path, self.document.graph)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not export the graph:\n{exc}")
            self.statusBar().showMessage(f"Export failed: {exc}", 8000)
            return
        self.statusBar().showMessage(f"Exported graph to {path}", 6000)

    def _import_graph(self) -> None:
        """Replace the graph with a validated `.fcomp.json` file (one undo step)."""
        chosen, _selected = QFileDialog.getOpenFileName(self, "Import Graph", "", GRAPH_FILTER)
        if not chosen:
            return
        try:
            graph = import_graph(chosen)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not import the graph:\n{exc}")
            self.statusBar().showMessage(f"Import failed: {exc}", 8000)
            return
        changed = self.document.replace_graph(graph)
        if changed:
            self._reset_after_graph_replace()
        message = f"Imported graph from {Path(chosen).name}"
        self._status_after_evaluation = message if changed else None
        self.statusBar().showMessage(message, 6000)

    def _reset_after_graph_replace(self) -> None:
        """Drop everything derived from the previous graph (selection, previews, composites, diagnostics)."""
        self.canvas.clear_selection()
        self.canvas.clear_collapsed()
        self.canvas.clear_viewer_images()
        self._active_viewer_id = None
        self._composites = {}
        self.composite = None
        self.diagnostics = []
        self.failed_nodes = set()
        self.panel.set_diagnostics([])
        self.properties.set_diagnostics([])
        self.properties.set_node(None)
        self._update_inspect_viewer()

    def _recover_graph(self) -> None:
        """Replace the graph with the one embedded in a PNG / EXR / SVG (one undo step; explicit only)."""
        chosen, _selected = QFileDialog.getOpenFileName(self, "Recover Graph", "", RECOVER_FILTER)
        if not chosen:
            return
        graph, error = read_embedded_graph(chosen)
        if error is not None:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not recover the graph:\n{error}")
            self.statusBar().showMessage(f"Recover failed: {error}", 8000)
            return
        changed = self.document.replace_graph(graph)
        if changed:
            self._reset_after_graph_replace()
        message = f"Recovered graph from {Path(chosen).name}"
        self._status_after_evaluation = message if changed else None
        self.statusBar().showMessage(message, 6000)

    def _delete_preset(self) -> None:
        """Delete a named preset, after asking which one."""
        names = sorted(load_presets(self._settings), key=str.casefold)
        if not names:
            self.statusBar().showMessage("No saved presets", 4000)
            return
        name, ok = QInputDialog.getItem(self, "Delete preset", "Preset:", names, 0, False)
        if not ok or not name:
            return
        answer = QMessageBox.question(self, "Delete preset", f"Delete the preset {name!r}?",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if delete_preset(self._settings, name):
            self.statusBar().showMessage(f"Deleted preset {name}", 5000)

    def save(self) -> None:
        """Write to the chosen destination; the first time this asks where (Save As)."""
        if self.composite is None:
            self.statusBar().showMessage("Nothing to save yet", 4000)
            return
        if self._last_saved is None:
            self.save_as()
            return
        self._write(self._last_saved, self._save_format, self._save_options)

    def save_as(self) -> None:
        """Ask for a new destination and encoding, then write the composite there."""
        if self.composite is None:
            self.statusBar().showMessage("Nothing to save yet", 4000)
            return
        default = str(self._last_saved) if self._last_saved is not None else self._default_save_path()
        dialog = CompositorSaveDialog(default, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        path = dialog.path()
        if not path.suffix:
            self.statusBar().showMessage("Choose a file name with an extension", 5000)
            return
        if path.exists():
            answer = QMessageBox.question(self, WINDOW_TITLE, f"{path.name} already exists. Overwrite it?",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._write(path, dialog.selected_format(), dialog.options())

    def _default_save_path(self) -> str:
        """A first guess beside the source render (`<stem>-composited.png`)."""
        if self._source_path:
            source = Path(self._source_path)
            return str(source.with_name(f"{source.stem}-composited.png"))
        return str(Path.home() / "composite.png")

    def _write(self, path: Path, fmt=None, options: SaveOptions | None = None) -> None:
        """Write the composite to `path`; the chosen format / options are reused by later saves."""
        if fmt is None:
            fmt = format_for_path(path)
        if options is None:
            options = SaveOptions()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            graph_json = json.dumps(self.document.graph.to_dict(), sort_keys=True, ensure_ascii=True)
            save_composite(self.composite, path, fmt, options, recipe(self.document.graph, self._source_path),
                           self._display_transform, graph_json=graph_json)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not save the composite:\n{exc}")
            return
        self._last_saved = path
        self._save_format = fmt
        self._save_options = options
        self.statusBar().showMessage(f"Saved {path}", 6000)

    # --- window -----------------------------------------------------------------------------------------------
    def save_state(self) -> None:
        """Remember the geometry, the display transform and the current graph."""
        self._settings.setValue(GEOMETRY_KEY, self.saveGeometry())
        save_display_transform(self._settings, self._display_transform)
        if self.document.source_path:
            self._persist()

    def bring_to_front(self) -> None:
        """Show, raise and focus the window (without changing its source)."""
        self._closing = False
        if self.cache is None:
            self.cache = NodeCache(config.COMPOSITOR_CACHE_BYTES)
        bring_to_front(self)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Save state; a child window hides (its graph is kept)."""
        self._closing = True
        self._close_inspect_dialog()                 # before the parented early return: no orphan dialog
        self._cleanup_evaluation()                   # no pending debounced evaluation or job survives
        self.save_state()
        if self.parent() is not None:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)

    def hideEvent(self, event) -> None:
        """Cancel pending work whenever the window is hidden (a child close hides rather than closes)."""
        self._close_inspect_dialog()
        self._cleanup_evaluation()
        super().hideEvent(event)


__all__ = ["CompositorWindow", "WINDOW_TITLE"]
