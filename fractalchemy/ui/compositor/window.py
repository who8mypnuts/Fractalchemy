"""The Compositor window: a Blender-style node graph over a rendered image.

A tool window of the main window (closing hides it).  It is handed only the **path** of a render; the
image is always re-read from disk (on open and on Refresh), so the compositor never carries a render's
array.  The graph persists in QSettings keyed by that path.  Editing re-evaluates on the GUI thread
after a short debounce (`config.COMPOSITOR_EVAL_MS`); the viewer shows the composite scaled to fit.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (QDialog, QFileDialog, QMainWindow, QMenu, QMessageBox, QSplitter, QStatusBar, QToolBar,
                               QToolButton, QWidget)

from ... import config
from ...compositor.document import CompositorDocument
from ...compositor.evaluate import evaluate, recipe, to_display_rgba8
from ...compositor.graph import CompositorGraph
from ...compositor.images import ImageLoadError, LoadedImage, load_image
from ...compositor.io import load_graph, save_graph
from ...compositor.nodes import GRADING_KINDS
from ...render.output import FORMATS
from ...widgets.icons import render_icon
from ...widgets.images import rgba_to_qimage
from ...widgets.theming import on_theme_changed
from ...widgets.windows import bring_to_front
from .canvas import GraphCanvas
from .panel import FactsPanel
from .save_dialog import CompositorSaveDialog, save_composite

WINDOW_TITLE = "Compositor"
SETTINGS_GROUP = "compositor"
GEOMETRY_KEY = f"{SETTINGS_GROUP}/geometry"
IMAGE_FILTER = ";;".join([f"{f.label} (*{' *'.join(f.extensions)})" for f in FORMATS if f.key != "svg"]
                         + ["All images (*.png *.tif *.tiff *.jpg *.jpeg *.bmp *.webp *.exr)"])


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
        self.image: LoadedImage | None = None
        self.composite = None
        self.document = CompositorDocument(CompositorGraph.default())
        self.canvas = GraphCanvas(self.document, self)
        self.panel = FactsPanel(self)
        self._timer = QTimer(self, singleShot=True, interval=config.COMPOSITOR_EVAL_MS)
        self._timer.timeout.connect(self._evaluate)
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
        self.add_menu = QMenu("Add node", self)
        for kind in GRADING_KINDS:
            self.add_menu.addAction(kind.title, lambda _checked=False, k=kind.key: self.canvas.add_node(k))
        self.add_button = QToolButton(self)
        self.add_button.setText("Add ▾")
        self.add_button.setMenu(self.add_menu)
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self.document.undo)
        self.redo_action = QAction("Redo", self)
        self.redo_action.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        self.redo_action.triggered.connect(self.document.redo)
        self.refresh_action = QAction("Refresh", self)
        self.refresh_action.setToolTip("Re-read the source file from disk and re-evaluate (Ctrl+R)")
        self.refresh_action.setShortcut(QKeySequence("Ctrl+R"))
        self.refresh_action.triggered.connect(self.refresh)
        self.save_action = QAction("Save…", self)
        self.save_action.setToolTip("Save the composite through the renderer's image writer (Ctrl+S)")
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(self.save)
        self.close_action = QAction("Close", self)
        self.close_action.triggered.connect(self.close)

        self.toolbar = QToolBar("Compositor", self)
        self.toolbar.setMovable(False)
        self.toolbar.addWidget(self.add_button)
        self.toolbar.addSeparator()
        for action in (self.undo_action, self.redo_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()
        for action in (self.refresh_action, self.save_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.close_action)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)

    def _build_layout(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(self.canvas)
        splitter.addWidget(self.panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([820, 330])
        self.setCentralWidget(splitter)
        self.resize(1160, 720)

    def _connect(self) -> None:
        self.canvas.add_requested.connect(self._show_add_menu)
        self.canvas.browse_requested.connect(self._browse)
        self.canvas.status.connect(lambda message: self.statusBar().showMessage(message, 6000))
        self.canvas.selection_changed.connect(lambda _node: self._refresh_actions())
        self.panel.browse_requested.connect(self._browse)
        self.panel.path_changed.connect(self._set_source_path)

    def _load_settings(self) -> None:
        try:
            geometry = self._settings.value(GEOMETRY_KEY)
            if geometry is not None:
                self.restoreGeometry(geometry)
        except (TypeError, ValueError):
            pass

    # --- source -----------------------------------------------------------------------------------------------
    def open_with_path(self, path: str | Path) -> None:
        """Open the compositor on `path`, restoring that image's own graph."""
        path = str(Path(path))
        if self._source_path and self._source_path != path:
            self._persist()
        graph = self._load_graph(path)
        self.document.set_graph(graph, path)
        self._source_path = path
        self.canvas.set_path(path)
        self.panel.set_path(path)
        self._read_source()

    def open_with_source(self, source: str | Path) -> None:
        """Alias for `open_with_path` (the render windows' hand-off)."""
        self.open_with_path(source)

    def _load_graph(self, path: str) -> CompositorGraph:
        return load_graph(self._settings, path)

    def _persist(self) -> None:
        """Store the current graph under the current source path (every edit, like render settings)."""
        save_graph(self._settings, self.document.source_path, self.document.graph)

    def _read_source(self) -> None:
        """(Re-)read the source file from disk and evaluate."""
        self._timer.stop()
        self._source_error = ""
        try:
            self.image = load_image(self._source_path)
        except (ImageLoadError, OSError, ValueError) as exc:
            self.image = None
            self._source_error = f"Source missing or unreadable: {exc}"
        self._show_facts()
        self._evaluate()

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
        self._persist()
        self._refresh_actions()
        self.statusBar().showMessage("Evaluating…")
        self._timer.start()

    def _evaluate(self) -> None:
        """Run the graph (GUI thread, debounced) and show the composite."""
        self.panel.set_problems(self.document.graph.validate())
        if self.image is None:
            self.composite = None
            self.canvas.set_viewer_image(None)
            self._show_facts()
            self._refresh_actions()
            return
        try:
            self.composite = evaluate(self.document.graph, self.image.pixels)
        except Exception as exc:  # noqa: BLE001 - a broken graph must not take the window down
            self.composite = None
            self.statusBar().showMessage(f"Could not evaluate the graph: {exc}", 8000)
        if self.composite is None:
            self.canvas.set_viewer_image(None)
        else:
            self.canvas.set_viewer_image(rgba_to_qimage(to_display_rgba8(self.composite)))
        self._show_facts()
        self._refresh_actions()
        if self.composite is not None:
            self.statusBar().showMessage(f"Composite {self.image.size_text}", 4000)

    def _show_facts(self) -> None:
        self.panel.set_source(self.image, self._source_error)
        if self.image is None:
            self.panel.set_composite("", self._source_error or "No source image")
        elif self.composite is None:
            self.panel.set_composite("", "The Output node has no input.")
        else:
            height, width = self.composite.shape[:2]
            self.panel.set_composite(f"{width} × {height}")
        self.panel.set_problems(self.document.graph.validate())

    def _refresh_actions(self) -> None:
        self.undo_action.setEnabled(self.document.can_undo)
        self.redo_action.setEnabled(self.document.can_redo)
        self.save_action.setEnabled(self.composite is not None)
        self.setWindowTitle(f"{WINDOW_TITLE} — {Path(self._source_path).name}" if self._source_path else WINDOW_TITLE)

    def _recolour(self, _theme=None) -> None:
        """A new theme: the facts are HTML (they name status colours) and the canvas paints its own colours."""
        self._show_facts()
        self.canvas.update()

    # --- actions ----------------------------------------------------------------------------------------------
    def _show_add_menu(self) -> None:
        self.add_menu.exec(self.canvas.mapToGlobal(self.canvas.rect().center()))

    def save(self) -> None:
        """Ask where / how, then write the composite through the shared writer."""
        if self.composite is None:
            self.statusBar().showMessage("Nothing to save yet", 4000)
            return
        default = str(Path(self._source_path).with_name(f"{Path(self._source_path).stem}-composited.png")) \
            if self._source_path else str(Path.home() / "composite.png")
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
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            save_composite(self.composite, path, dialog.selected_format(), dialog.options(),
                           recipe(self.document.graph, self._source_path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, WINDOW_TITLE, f"Could not save the composite:\n{exc}")
            return
        self._last_saved = path
        self.statusBar().showMessage(f"Saved {path}", 6000)

    # --- window -----------------------------------------------------------------------------------------------
    def save_state(self) -> None:
        """Remember the geometry and the current graph."""
        self._settings.setValue(GEOMETRY_KEY, self.saveGeometry())
        if self.document.source_path:
            self._persist()

    def bring_to_front(self) -> None:
        """Show, raise and focus the window (without changing its source)."""
        bring_to_front(self)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Save state; a child window hides (its graph is kept)."""
        self.save_state()
        if self.parent() is not None:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)


__all__ = ["CompositorWindow", "WINDOW_TITLE"]
