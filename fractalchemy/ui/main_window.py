"""Top-level application window: Fractal Library on the left, the fractal viewport in the centre.

Menus (File / Edit / View / Windows / Help), a toolbar, and a status bar showing the
loaded fractal, render facts, the progressive pass counter and a progress bar. The
Transform Editor, the Gradient Library, the Animation window, the Script Editor, the Formula Editor, the 3D
Editor, the Fragments window and the Render Image window are separate tool windows opened from *Windows* or the toolbar.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QGuiApplication
from PySide6.QtWidgets import QFileDialog, QMainWindow, QMenu, QMessageBox, QToolButton

from .. import config
from ..fractal.defaults import blank_flame
from ..fractal.formats import flame_from_text, load_flame, open_dialog_filter
from ..fractal.formats.clipboard import CLIPBOARD_FORMATS, flame_to_text as clipboard_text
from ..fractal.scene import Flame
from ..library.catalog import FRACTAL_CATALOG
from ..library.context_menu import LibraryContextMenu
from ..library.controller import LibraryController
from ..library.dialog import EditLibraryDialog
from ..library.items import LibraryItem
from ..library.roots import LibraryRoots
from ..render.service import RenderService
from ..widgets.collapsible_splitter import CollapsibleSplitter
from ..widgets.icons import (action_icon, animation_icon, editor_icon, formula_icon, fragments_icon, gradient_icon, mutation_icon,
                             render_icon, script_icon, three_d_icon)
from ..widgets.logo import logo_icon, wordmark_pixmap
from ..widgets.theme_menu import ThemeMenu
from ..widgets.windows import bring_to_front
from .animation_window import AnimationWindow
from .background import run_in_background
from .compositor import CompositorWindow
from .editor_window import EditorWindow
from .fractal_document import FractalDocument
from .fractal_file_actions import FractalFileActions
from .fractal_library_panel import LIST_ICON_SIZE, FractalLibraryPanel
from .fractal_viewport import FractalViewport
from .gradient_library_window import GradientLibraryWindow
from .gradient_link import GradientLink
from .loader import load_ui
from .render_status import RenderStatus
from .render_window import RenderWindow
from .inspector_panel import InspectorPanel
from .thumbnails import ThumbnailProvider
from .commands import PaletteShortcut
from .recent_files import RecentFiles
from .script_tools import ScriptTools
from .recovery import DISCARD, RESTORE, RecoveryKeeper, ask_recovery, populate_recover_menu
from .undo_labels import show_undo_state
from .viewer_bar import ViewerBar

UI_FILE = Path(__file__).resolve().parents[2] / "ui" / "main_window.ui"
CUSTOM_WIDGETS = {
    "FractalLibraryPanel": FractalLibraryPanel,
    "FractalViewport": FractalViewport,
    "ViewerBar": ViewerBar,
    "InspectorPanel": InspectorPanel,
    "CollapsibleSplitter": CollapsibleSplitter,
}
SCANNING_MESSAGE = "Scanning fractal library…"
LIBRARY_PANE_WIDTH = 300
INSPECTOR_PANE_WIDTH = 320
MESSAGE_MS = 6000
GUIDES_KEY = "viewer/guides"
GUIDE_KINDS_KEY = "viewer/guide_kinds"
ABOUT_TEXT = (
    f"<h3>{config.APP_NAME} {config.APP_VERSION}</h3>"
    "<p>A fractal flame viewer, gradient editor and library, growing into a full fractal editor.</p>"
    "<p>Reads Apophysis / flam3 (<code>.flame</code>), Chaotica (<code>.chaos</code>) and Fractalchemy "
    "(<code>.fa</code>) fractals; renders previews on the GPU (OpenGL) with a multithreaded CPU fallback.</p>"
)


class MainWindow(QMainWindow):
    """Application shell: fractal library + viewport, menus, toolbar, status bar, and the tool windows."""
    def __init__(self, roots: LibraryRoots | None = None, fractal_roots: LibraryRoots | None = None,
                 prefer_gpu: bool = True, settings: QSettings | None = None):
        """Args:
            roots: Gradient library folders; defaults to the persisted list.
            fractal_roots: Fractal library folders; defaults to the persisted list.
            prefer_gpu: Try the OpenGL preview engine first (tests may force the CPU engine).
            settings: Store for preferences such as preview quality; defaults to the application's.
        """
        super().__init__()
        load_ui(self, UI_FILE, CUSTOM_WIDGETS)
        self.setWindowIcon(logo_icon())
        self._prefer_gpu = prefer_gpu
        self.render_service = RenderService(self, prefer_gpu=prefer_gpu)
        self.document = FractalDocument(self)
        self.status = RenderStatus(self.statusBar())
        self.viewport.bind(self.document, self.render_service)
        self.fractal_library = LibraryController(
            self.fractalLibraryPanel.model, fractal_roots or LibraryRoots(parent=self, key=FRACTAL_CATALOG.roots_key), self)
        self.fractal_menu = LibraryContextMenu(self.fractal_library, self.open_item, self,
                                               extra_actions=[("Breed with Current Fractal", self.breed_with_item)],
                                               selection_actions=[("Run Script on Selection…", lambda _items: self.scripts.show_batch("selection"))])
        self.thumbnails = ThumbnailProvider(self.render_service, self.fractalLibraryPanel.model, self)
        self._formula_browser = None
        self._random_window = None
        self._formula_editor = None
        self._three_d = None
        self._fragments = None
        self._mutation = None
        self._batch: list[Flame] = []          # generated fractals shown in the library's temporary area
        self._batch_showing: int | None = None
        self.files = FractalFileActions(self.document, self)
        self.gradient_library = GradientLibraryWindow(roots, self)
        self.gradient_link = GradientLink(self.document, self.gradient_library, self.viewport, self)
        self.compositor = CompositorWindow(self, settings if settings is not None else QSettings())
        self.render_window = RenderWindow(self.document, self, settings if settings is not None else QSettings(),
                                          rate_hint=self._preview_rate, compositor=self.compositor)
        self.editor = EditorWindow(self.document, self.render_service, self, settings if settings is not None else QSettings())
        self.animation = AnimationWindow(self.document, self.render_service, self.show_flame, self,
                                         settings if settings is not None else QSettings())
        self.animation.rate_hint = self._preview_rate
        self.splitter.first_label, self.splitter.last_label = "fractal library", "inspector"
        self.splitter.set_first_width(LIBRARY_PANE_WIDTH)
        self.splitter.set_last_width(INSPECTOR_PANE_WIDTH)
        for pane, stretch in ((0, 0), (1, 1), (2, 0)):   # window resizes go to the viewport, not the side panes
            self.splitter.setStretchFactor(pane, stretch)
        self._settings = settings if settings is not None else QSettings()
        self.inspectorPanel.attach_settings(self._settings)
        self.inspectorPanel.bind(self.document)
        self.scripts = ScriptTools(self)
        self.palette = PaletteShortcut(self, self._settings)
        self.actionPalette = QAction("Command Palette…", self)
        self.actionPalette.setToolTip("Find and run any command by typing part of its name (Ctrl+K, in every window)")
        self.actionPalette.triggered.connect(lambda: self.palette.open(self))
        self.menuHelp.insertAction(self.menuHelp.actions()[0], self.actionPalette)
        self.actionCompare = QAction("Compare with Original", self)
        self.actionCompare.setCheckable(True)
        self.actionCompare.setToolTip("Show the fractal as it was loaded or last saved (hold \\ for a quick look; Shift+\\: before the "
                                      "last edit)")
        self.actionCompare.toggled.connect(lambda on: self.compare(on))
        self.menuView.insertAction(self.actionZoomFit, self.actionCompare)
        self.inspectorPanel.history.compare_requested.connect(self.compare_with)
        self.recent = RecentFiles(self._settings, self)
        self.menuOpenRecent = QMenu("Open Recent", self)
        self.menuOpenRecent.setToolTipsVisible(True)
        self.menuFile.insertMenu(self.actionSaveFractal, self.menuOpenRecent)
        self.menuOpenRecent.aboutToShow.connect(lambda: self.recent.populate(self.menuOpenRecent, self.open_recent))
        self.recovery = RecoveryKeeper(self.document, parent=self)
        self.menuRecover = QMenu("Recover", self)
        self.menuRecover.setToolTipsVisible(True)
        self.menuFile.insertMenu(self.actionSaveFractal, self.menuRecover)
        self.menuRecover.aboutToShow.connect(lambda: populate_recover_menu(self.menuRecover, self.recovery, self._recovery_failed))
        self.menuCopyAs = QMenu("Copy Parameters As", self)
        for fmt, title in CLIPBOARD_FORMATS.items():
            self.menuCopyAs.addAction(title, lambda _c=False, f=fmt: self.copy_parameters(f))
        self.menuEdit.insertMenu(self.actionPasteParameters, self.menuCopyAs).setEnabled(False)
        self._connect_actions()
        self._connect_document()
        self._connect_library()
        self._connect_render()
        self._connect_viewer_controls()
        self.render_service.start()
        self.fractal_library.rescan_all()
        QTimer.singleShot(0, self.offer_recovery)

    # --- wiring -------------------------------------------------------------
    def _connect_actions(self) -> None:
        self.actionGradientLibrary.setIcon(gradient_icon())
        self.actionGradientLibrary.triggered.connect(self.show_gradient_library)
        self.actionRenderImage.setIcon(render_icon())
        self.actionRenderImage.triggered.connect(self.show_render_window)
        self.actionCompositor.setIcon(render_icon())
        self.actionCompositor.triggered.connect(self.show_compositor)
        self.actionEditor.setIcon(editor_icon("editor"))
        self.actionEditor.triggered.connect(self.show_editor)
        self.actionAnimation.setIcon(animation_icon())
        self.actionAnimation.triggered.connect(self.show_animation)
        self.actionNewFractal.setIcon(action_icon("new"))
        self.actionNewFractal.triggered.connect(self.new_fractal)
        self.actionOpenFractal.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_DialogOpenButton))
        self.actionOpenFractal.triggered.connect(self.open_file)
        self.actionSaveFractal.setIcon(action_icon("save"))
        self.actionSaveFractal.triggered.connect(self.files.save)
        self.actionSaveAs.setIcon(action_icon("save-as"))
        self.actionSaveAs.setMenu(self.menuSaveAs)
        self.actionSaveAs.triggered.connect(self.files.save_as_new_file)
        save_as_button = self.toolBar.widgetForAction(self.actionSaveAs)
        if isinstance(save_as_button, QToolButton):
            save_as_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.actionSaveAsNewEntry.triggered.connect(self.files.save_as_new_entry)
        self.actionSaveAsNewFile.triggered.connect(self.files.save_as_new_file)
        self.actionSaveAsIntoFile.triggered.connect(self.files.save_as_into_file)
        self.actionUndo.setIcon(action_icon("undo"))
        self.actionRedo.setIcon(action_icon("redo"))
        self.actionUndo.triggered.connect(self.document.undo)
        self.actionRedo.triggered.connect(self.document.redo)
        self.actionCopyParameters.setIcon(action_icon("copy"))
        self.actionPasteParameters.setIcon(action_icon("paste"))
        self.actionCopyParameters.triggered.connect(lambda: self.copy_parameters())
        self.actionPasteParameters.triggered.connect(self.paste_parameters)
        self.files.status.connect(self._message)
        self.files.entry_written.connect(self._on_fractal_written)
        self.actionGradientLibrary.setIcon(gradient_icon())
        self.actionGradientLibrary.triggered.connect(self.show_gradient_library)
        self.actionEditFractalLibrary.triggered.connect(self.edit_fractal_library)
        self.actionToggleFractalLibrary.toggled.connect(lambda shown: self.splitter.set_collapsed(not shown))
        self.actionRefreshFractalLibrary.triggered.connect(self.fractal_library.rescan_all)
        self.actionThumbnailView.toggled.connect(self.fractalLibraryPanel.set_thumbnail_view)
        self.actionExit.triggered.connect(self.close)
        self.actionAbout.triggered.connect(self.about)
        self.actionFormulas.triggered.connect(lambda: self.show_formulas())
        self.actionRandomBatch.setIcon(action_icon("random"))
        self.actionRandomBatch.triggered.connect(self.show_random_batch_window)
        self.actionMutate.setIcon(mutation_icon())
        self.actionMutate.triggered.connect(lambda: self.show_mutation())
        self.actionScriptEditor.setIcon(script_icon())
        self.actionScriptEditor.triggered.connect(lambda: self.show_script_editor())
        self.actionFormulaEditor.setIcon(formula_icon())
        self.actionFormulaEditor.triggered.connect(lambda: self.show_formula_editor())
        self.actionThreeDEditor.setIcon(three_d_icon())
        self.actionThreeDEditor.triggered.connect(lambda: self.show_three_d_editor())
        self.actionFragments.setIcon(fragments_icon())
        self.actionFragments.triggered.connect(lambda: self.show_fragments())
        self.actionAboutQt.triggered.connect(lambda: QMessageBox.aboutQt(self, f"About Qt — {config.APP_NAME}"))
        self.menuView.insertAction(self.actionShowStatusBar, self.toolBar.toggleViewAction())
        self.theme_menu = ThemeMenu(self)               # View ▸ Theme: the whole application's colours
        self.menuView.insertMenu(self.toolBar.toggleViewAction(), self.theme_menu)
        self.menuView.insertSeparator(self.toolBar.toggleViewAction())
        self.actionShowStatusBar.toggled.connect(self.statusBar().setVisible)
        self.splitter.collapsed_changed.connect(lambda collapsed: self.actionToggleFractalLibrary.setChecked(not collapsed))
        self.actionToggleInspector.toggled.connect(lambda shown: self.splitter.set_last_collapsed(not shown))
        self.splitter.last_collapsed_changed.connect(lambda collapsed: self.actionToggleInspector.setChecked(not collapsed))
        self.actionZoomFit.triggered.connect(self.viewport.zoom_to_fit)
        self.actionZoomActual.triggered.connect(lambda: self.viewport.set_zoom(1.0))

    def _connect_document(self) -> None:
        self.document.flame_replaced.connect(self._on_flame_replaced)
        self.document.camera_changed.connect(self._on_camera_changed)
        self.document.palette_changed.connect(self._on_palette_changed)
        self.document.coloring_changed.connect(self.inspectorPanel.info.show_coloring)
        self.document.modified_changed.connect(self._on_modified_changed)
        self.document.undo_changed.connect(self._on_undo_changed)
        self.document.flame_restored.connect(self._on_flame_restored)
        self.document.xform_changed.connect(self._on_xform_changed)
        self.document.transforms_changed.connect(self._on_xform_changed)
        self._info_timer = QTimer(self, singleShot=True, interval=config.EDIT_RENDER_DELAY_MS)
        self._info_timer.timeout.connect(self._on_flame_restored)
        self.inspectorPanel.info.formula_activated.connect(self.show_formulas)

    def _connect_library(self) -> None:
        panel = self.fractalLibraryPanel
        panel.add_requested.connect(self.add_fractal_folder)
        panel.edit_requested.connect(self.edit_fractal_library)
        panel.item_chosen.connect(self.open_item)
        panel.menu_requested.connect(lambda item, pos: self.fractal_menu.show(item, panel.tree.selected_items(), pos))
        panel.view_mode_changed.connect(self._set_thumbnail_view)
        self.fractal_library.status.connect(self._message)
        self.fractal_library.failed.connect(self._report_library_error)
        self.fractal_library.scanning.connect(self._show_scanning)
        self.fractal_library.file_changed_externally.connect(self._on_external_change)

    def _connect_render(self) -> None:
        self.render_service.engine_ready.connect(self.status.set_engine)
        self.viewport.render_progress.connect(self.status.show_progress)
        self.viewport.render_progress.connect(self.inspectorPanel.info.show_render)
        self.viewport.render_failed.connect(lambda message: self._message(f"Cannot render: {message}"))

    def _connect_viewer_controls(self) -> None:
        bar, panel, view = self.viewerBar, self.inspectorPanel, self.viewport
        bar.zoom_requested.connect(view.set_zoom)
        bar.resolution_chosen.connect(self.document.set_image_size)
        bar.guides_changed.connect(self._on_guides_changed)
        self.actionShowGuides.toggled.connect(lambda shown: bar.set_guides(shown) if shown != bar.guides_shown else None)
        view.view_changed.connect(bar.show_zoom)
        self._load_guides()
        panel.render_settings_changed.connect(self._apply_render_settings)
        panel.render_options_changed.connect(self._apply_render_options)
        self._apply_render_settings(panel.passes, panel.quality, render=False)
        self._apply_render_options(panel.oversample, panel.filter_radius, panel.refine_to, render=False)

    def _load_guides(self) -> None:
        """Restore the guides overlay (shown / which lines) from the settings."""
        kinds = self._settings.value(GUIDE_KINDS_KEY, None)
        shown = self._settings.value(GUIDES_KEY, "false") in ("true", True, "True")
        if isinstance(kinds, str):
            kinds = [k for k in kinds.split(",") if k]
        self.viewerBar.set_guides(shown, None if kinds is None else tuple(kinds))

    def _on_guides_changed(self, shown: bool, kinds) -> None:
        self.viewport.set_guides(shown, kinds)
        if self.actionShowGuides.isChecked() != shown:
            self.actionShowGuides.setChecked(shown)
        self._settings.setValue(GUIDES_KEY, shown)
        self._settings.setValue(GUIDE_KINDS_KEY, ",".join(kinds))

    def _apply_render_settings(self, passes: int, quality: float, render: bool = True) -> None:
        self._set_render_settings(self.viewport.settings.with_effort(passes, quality), render)

    def _apply_render_options(self, oversample: int, filter_radius: float, refine_to: float, render: bool = True) -> None:
        self._set_render_settings(self.viewport.settings.with_filter(oversample, filter_radius).with_refine(refine_to), render)

    def _set_render_settings(self, settings, render: bool) -> None:
        if render:
            self.viewport.set_render_settings(settings)
        else:
            self.viewport.settings = settings

    # --- fractal loading ----------------------------------------------------
    def new_fractal(self) -> None:
        """*File ▸ New Fractal*: show an untitled blank fractal and open the Transform Editor on it."""
        self.show_flame(blank_flame())
        self.show_editor()
        self._message("New fractal — add transforms in the Transform Editor")

    def open_file(self) -> None:
        """Prompt for a fractal file and show its first flame."""
        start = str(self.document.source_path.parent) if self.document.source_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "Open fractal", start, open_dialog_filter())
        if path:
            self.open_file_path(Path(path))

    def open_file_path(self, path: Path, index: int = 0) -> None:
        """Show `path` in the library's temporary area (browsable like any file) and load flame `index` of it."""
        self._forget_batch()
        self.fractal_library.show_file(path)
        self.open_path(path, index)

    # --- before / after --------------------------------------------------------------------------------------------
    def compare(self, on: bool, before_last_edit: bool = False) -> None:
        """Show the fractal as loaded or last saved (or, with `before_last_edit`, as it was before the last edit) in place of
        the fractal, or the fractal again."""
        doc = self.document
        if not on or doc.flame is None:
            self.viewport.set_compare(None)
            return
        if before_last_edit and doc.can_undo:
            self.viewport.set_compare(doc.state_at(doc.history_position - 1), f"Before: {doc.undo_label}")
        elif doc.original is not None:
            self.viewport.set_compare(doc.original, "As saved" if doc.saved_position not in (None, 0) else "As loaded")

    def compare_with(self, flame) -> None:
        """The History tab's *Compare with this state*: shown until *View ▸ Compare* is switched off."""
        self.viewport.set_compare(flame, "An earlier state")
        if not self.actionCompare.isChecked():
            self.actionCompare.blockSignals(True)
            self.actionCompare.setChecked(True)
            self.actionCompare.blockSignals(False)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override: hold \ to compare
        if event.key() == Qt.Key.Key_Backslash and not event.isAutoRepeat() and not self.actionCompare.isChecked():
            self.compare(True, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Backslash and not event.isAutoRepeat() and not self.actionCompare.isChecked():
            self.compare(False)
            return
        super().keyReleaseEvent(event)

    def offer_recovery(self) -> None:
        """At start-up: offer the newest fractal a crashed session left unsaved (the rest stay under File ▸ Recover)."""
        orphans = self.recovery.orphans()
        if not orphans:
            return
        entry = orphans[0]
        answer = ask_recovery(self, entry, len(orphans) - 1)
        if answer == RESTORE and not self.recovery.restore(entry):
            self._recovery_failed(entry)
        elif answer == DISCARD:
            self.recovery.discard(entry)

    def _recovery_failed(self, entry) -> None:
        self._report_error("Cannot recover fractal", OSError(f"The recovery copy of '{entry.name}' is damaged and was removed."))

    def open_recent(self, path: Path, index: int) -> None:
        """*File ▸ Open Recent*: the file in the temporary area (unless the library has it), that entry shown."""
        if self.fractal_library.root_of(path) is None:
            self.open_file_path(path, index)
        else:
            self.open_path(path, index)

    def _forget_batch(self) -> None:
        self._batch = []
        self._batch_showing = None
        self.thumbnails.set_virtual(None)

    def open_item(self, item: LibraryItem) -> None:
        """Show the flame a library row refers to (generated ones come from memory)."""
        if item.virtual:
            self.show_batch_entry(item.index)
        elif not self.document.is_showing(item.path, item.index):
            self.open_path(item.path, item.index)

    def open_path(self, path: Path, index: int = 0, quiet: bool = False) -> None:
        """Load flame `index` of `path` on a worker thread, then show it (`quiet`: a failure is a status message, not a
        dialog — the file watcher's reloads, which can catch a file mid-write)."""
        self._message(f"Loading {path.name}…")
        report = (lambda exc: self._message(f"Could not re-read {path.name}: {exc}")) if quiet else \
            (lambda exc: self._report_error("Could not open fractal", exc))
        run_in_background(load_flame, path, index, on_done=lambda flame: self._loaded(flame, path, index), on_error=report)

    def show_flame(self, flame: Flame) -> None:
        """Show a flame that did not come from a file."""
        self._batch_showing = None
        self.document.replace(flame)

    # --- random batch -------------------------------------------------------
    def show_random_batch_window(self) -> None:
        """Open (or raise) the Random Batch window."""
        if self._random_window is None:
            from .random_batch_window import RandomBatchWindow
            self._random_window = RandomBatchWindow(self, self._settings)
            self._random_window.batch_ready.connect(self.show_random_batch)
            self._random_window.status.connect(self._message)
        else:
            self._random_window.populate()   # formulas added meanwhile
        bring_to_front(self._random_window)

    # --- mutate & breed -----------------------------------------------------
    @property
    def mutation_window(self):
        """The Mutate & Breed window (created on first use; hidden rather than destroyed when closed)."""
        if self._mutation is None:
            from .mutation_window import MutationWindow
            self._mutation = MutationWindow(self.document, self.render_service, self, self._settings)
            self._mutation.open_requested.connect(self.show_flame)
            self.scripts.link_mutation_window(self._mutation)
        return self._mutation

    def show_mutation(self) -> None:
        """Open (or raise) the Mutate & Breed window on the fractal shown here."""
        self.mutation_window.bring_to_front()

    def breed_with_item(self, item: LibraryItem) -> None:
        """Fractal Library ▸ *Breed with Current Fractal*: the row becomes parent B of the Mutate & Breed window's Breed tab."""
        window = self.mutation_window
        window.show_breeding()
        if item.virtual:                                   # a generated fractal: it lives in memory
            if 0 <= item.index < len(self._batch):
                window.set_parent_b(self._batch[item.index], "Randomly Generated")
        else:
            window.load_parent_b(item.path, item.index)
        window.bring_to_front()

    # --- script editor ------------------------------------------------------
    @property
    def script_editor(self):
        """The Script Editor window (created on first use; hidden rather than destroyed when closed)."""
        return self.scripts.editor

    @property
    def _script_editor(self):
        """The Script Editor if it has been created (None otherwise)."""
        return self.scripts._editor

    def show_script_editor(self, tab: str | None = None) -> None:
        """Open (or raise) the Script Editor, optionally on one of its drawer tabs."""
        editor = self.script_editor
        editor.bring_to_front()
        if tab:
            editor.show_tab(tab)

    # --- formula editor -----------------------------------------------------
    @property
    def formula_editor(self):
        """The Formula Editor window (created on first use; hidden rather than destroyed when closed)."""
        if self._formula_editor is None:
            from .formula_editor_window import FormulaEditorWindow
            self._formula_editor = FormulaEditorWindow(self.render_service, self.gradient_library, self, self._settings,
                                                       flame_source=lambda: self.document.flame)
            self._formula_editor.session.formulas_changed.connect(self._on_formulas_changed)
            self._formula_editor.flame_sent.connect(self.show_flame)
        return self._formula_editor

    def show_formula_editor(self, name: str | None = None) -> None:
        """Open (or raise) the Formula Editor, optionally loading formula `name` into it."""
        editor = self.formula_editor
        editor.bring_to_front()
        if name:
            editor.load_formula(name)

    # --- 3D editor ------------------------------------------------------------
    @property
    def three_d_editor(self):
        """The 3D Editor window (created on first use; hidden rather than destroyed when closed)."""
        if self._three_d is None:
            from .three_d import ThreeDWindow
            self._three_d = ThreeDWindow(self.render_service, self, self._settings, main_document=self.document,
                                         prefer_gpu=self._prefer_gpu)
            self._three_d.flame_sent.connect(self.show_flame)
            self._three_d.status.connect(self._message)
            self._three_d.formulas_changed.connect(self._on_formulas_changed)
        return self._three_d

    def show_three_d_editor(self, use_main: bool | None = None) -> None:
        """Open (or raise) the 3D Editor; it pulls the main window's fractal when it has none yet (or when `use_main`)."""
        editor = self.three_d_editor
        if use_main or (use_main is None and editor.document.flame is None and self.document.flame is not None):
            editor.use_main_fractal()
        editor.bring_to_front()

    # --- fragments ------------------------------------------------------------
    @property
    def fragments_window(self):
        """The Fragments window (created on first use; hidden rather than destroyed when closed)."""
        if self._fragments is None:
            from .fragments import FragmentsWindow
            self._fragments = FragmentsWindow(self, self._settings, prefer_gpu=self._prefer_gpu,
                                              gradient_provider=lambda: self.gradient_library.document.gradient,
                                              three_d=lambda: self.three_d_editor)
            self._fragments.status.connect(self._message)
        return self._fragments

    def show_fragments(self, path: Path | str | None = None) -> None:
        """Open (or raise) the Fragments window, optionally opening a fragment file in it."""
        window = self.fragments_window
        window.bring_to_front()
        if path:
            window.open_path(Path(path))

    def _on_formulas_changed(self) -> None:
        """A formula was saved or deleted in the Formula Editor: every list of formulas is stale."""
        self.editor.variations_tab.populate()
        self.editor.variables_tab.refresh()
        if self._random_window is not None:
            self._random_window.populate()
        if self._formula_browser is not None:
            self._formula_browser.populate()
        if self._mutation is not None:
            self._mutation.refresh_formulas()

    def show_random_batch(self, flames: list) -> None:
        """Put generated flames in the library's temporary area (under 'Randomly Generated') and show the first."""
        from .random_batch_window import BATCH_NAME
        self._batch = [f.copy() for f in flames]
        self._batch_showing = None
        self.thumbnails.set_virtual(Path(BATCH_NAME), self._batch)
        self.fractal_library.show_virtual(BATCH_NAME, [f.name for f in self._batch])
        if self._batch:
            self.show_batch_entry(0)

    def show_batch_entry(self, index: int) -> None:
        """Show generated flame `index` (kept in memory; Save writes it to a file of your choosing)."""
        if not 0 <= index < len(self._batch) or self._batch_showing == index:
            return
        self._batch_showing = index
        self.document.replace(self._batch[index])
        self._message(f"Showing generated fractal {index + 1} of {len(self._batch)} — not saved yet")

    def _loaded(self, flame: Flame, path: Path, index: int) -> None:
        self._batch_showing = None
        self.document.replace(flame, path, index)
        self.recent.add(path, index, flame.name)
        self._message(f"Loaded '{flame.name}' from {path.name}")

    def copy_parameters(self, fmt: str = "fa") -> None:
        """Put the fractal's parameters (gradient included) on the clipboard: `.fa` text, Apophysis `<flame>` XML (`flame`)
        or a Chaotica world (`chaos`)."""
        flame = self.document.flame
        if flame is None:
            return
        QGuiApplication.clipboard().setText(clipboard_text(flame, fmt))
        self._message(f"Copied the parameters of '{flame.name}'" + ("" if fmt == "fa" else f" as {CLIPBOARD_FORMATS[fmt]}"))

    def paste_parameters(self) -> None:
        """Replace the shown fractal with parameters from the clipboard (.fa, <flame> XML or a Chaotica world)."""
        text = QGuiApplication.clipboard().text()
        try:
            flame = flame_from_text(text)
        except Exception as exc:  # noqa: BLE001 - parse errors of any of the formats
            self._report_error("Cannot paste parameters", exc)
            return
        self.document.paste(flame)
        self._message(f"Pasted '{flame.name}'" + (f" — ignored: {', '.join(flame.unsupported)}" if flame.unsupported else ""))

    def _on_fractal_written(self, path: Path, index: int) -> None:
        if self.document.flame is not None:
            self.recent.add(path, index, self.document.flame.name)
        library = self.fractal_library
        if library.root_of(path) is None and library.open_file != path and not self._batch:
            library.show_file(path)       # a new file outside the library: browse it from the temporary area
        else:
            library.rescan_containing(path)   # (a generated batch stays on show so the rest can be saved too)
        self._on_flame_replaced()   # the source (file, entry) changed: status bar, Info tab, title

    def _on_modified_changed(self, modified: bool) -> None:
        self.actionSaveFractal.setEnabled(self.document.flame is not None)
        self._update_title()

    def _on_undo_changed(self, can_undo: bool, can_redo: bool) -> None:
        show_undo_state(self.document, self.actionUndo, self.actionRedo)

    def _on_xform_changed(self, *_args) -> None:
        """A transform was edited: refresh the status bar / Info tab once the edits pause (not on every drag step)."""
        self._update_title()
        self._info_timer.start()

    def _on_flame_restored(self) -> None:
        """Undo / redo / paste: everything may have changed."""
        flame = self.document.flame
        self.status.show_fractal(flame, self.document.source_path.name if self.document.source_path else "")
        self.viewerBar.show_flame(flame)
        self.inspectorPanel.info.show_flame(flame, self.document.source_path, self.document.source_index)
        self._update_title()

    def _update_title(self) -> None:
        flame = self.document.flame
        star = "*" if self.document.modified else ""
        self.setWindowTitle(f"{config.APP_NAME} — {flame.name}{star}" if flame else config.APP_NAME)

    # --- library slots ------------------------------------------------------
    def add_fractal_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add folder to the fractal library")
        if folder and not self.fractal_library.roots.add(Path(folder)):
            self._message("That folder is already in the fractal library")

    def edit_fractal_library(self) -> None:
        EditLibraryDialog(self.fractal_library, self.add_fractal_folder, self).exec()

    def _set_thumbnail_view(self, thumbnails: bool) -> None:
        self.thumbnails.set_enabled(thumbnails)
        self.fractalLibraryPanel.apply_icon_size(self.thumbnails.size if thumbnails else LIST_ICON_SIZE)
        if self.actionThumbnailView.isChecked() != thumbnails:
            self.actionThumbnailView.setChecked(thumbnails)

    def _show_scanning(self, busy: bool) -> None:
        if busy:
            self.statusBar().showMessage(SCANNING_MESSAGE)
        elif self.statusBar().currentMessage() == SCANNING_MESSAGE:
            self.statusBar().clearMessage()

    def _on_external_change(self, path: Path) -> None:
        """Reload the shown flame if another program changed its file (not our own gradient saves)."""
        if path == self.document.source_path and not self.gradient_library.files.wrote_recently(path) \
                and not self.files.wrote_recently(path):
            self.open_path(path, self.document.source_index, quiet=True)

    # --- other slots --------------------------------------------------------
    def show_gradient_library(self) -> None:
        """Open the Gradient Library window, or bring it to the front if it is already open."""
        self.gradient_library.bring_to_front()

    def show_render_window(self) -> None:
        """Open the Render Image window (a render in progress keeps its progress view)."""
        self.render_window.bring_to_front()

    def show_compositor(self) -> None:
        """Open the Compositor (or bring it to the front); with no render yet it shows the default graph."""
        self.compositor.bring_to_front()

    def show_editor(self) -> None:
        """Open the Transform Editor (or bring it to the front); it edits the fractal shown here."""
        self.editor.bring_to_front()

    def show_animation(self) -> None:
        """Open the Animation window (or bring it to the front); keyframes are captured from the fractal shown here."""
        self.animation.bring_to_front()

    def _preview_rate(self) -> tuple[str, float] | None:
        """(engine, samples/s) of the last viewport render, for the Render window's time estimate."""
        stats = self.viewport.stats
        if stats is None or stats.samples_per_second <= 0:
            return None
        return stats.engine, stats.samples_per_second

    def about(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(f"About {config.APP_NAME}")
        box.setIconPixmap(wordmark_pixmap(72))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(ABOUT_TEXT)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def show_formulas(self, name: str = "") -> None:
        """Open (or raise) the formula browser, on formula `name` if given."""
        if self._formula_browser is None:
            from .formula_browser import FormulaBrowser
            self._formula_browser = FormulaBrowser(self)
        if name:
            self._formula_browser.select(name)
        bring_to_front(self._formula_browser)

    def _on_flame_replaced(self) -> None:
        flame = self.document.flame
        source = self.document.source_path.name if self.document.source_path else ""
        self.status.show_fractal(flame, source)
        self.status.show_idle()
        self.viewerBar.show_flame(flame)
        self.inspectorPanel.info.show_flame(flame, self.document.source_path, self.document.source_index)
        for action in (self.actionSaveFractal, self.actionSaveAs, self.actionCopyParameters, self.menuCopyAs.menuAction()):
            action.setEnabled(flame is not None)
        self._update_title()

    def _on_camera_changed(self) -> None:
        flame = self.document.flame
        if flame is not None:
            cx, cy = flame.camera.center
            self._message(f"center {cx:.4f}, {cy:.4f}   zoom {flame.camera.zoom:.2f}", 2000)
        self.inspectorPanel.info.show_camera()

    def _on_palette_changed(self) -> None:
        self._message("Gradient applied to the fractal", 2000)
        self.inspectorPanel.info.show_palette()

    def _message(self, text: str, ms: int = MESSAGE_MS) -> None:
        self.statusBar().showMessage(text, ms)

    def _report_error(self, title: str, exc: Exception) -> None:
        self._message(f"{title}: {exc}")
        QMessageBox.warning(self, title, str(exc))

    def _report_library_error(self, message: str) -> None:
        self._message(message)
        QMessageBox.warning(self, "Fractal Library", message)

    # --- Qt overrides -------------------------------------------------------
    def closeEvent(self, event: QCloseEvent) -> None:
        """Quitting closes the tool windows too, so check for unsaved fractal and gradient edits first."""
        if not self.files.confirm_discard():
            event.ignore()
            return
        if not self.gradient_library.files.confirm_discard():
            event.ignore()
            return
        if not self.render_window.confirm_quit():
            event.ignore()
            return
        if not self.animation.confirm_discard():
            event.ignore()
            return
        if self.animation.render_window is not None and not self.animation.render_window.confirm_quit():
            event.ignore()
            return
        if self._three_d is not None and not self._three_d.confirm_quit():
            event.ignore()
            return
        if self._fragments is not None and not self._fragments.confirm_quit():
            event.ignore()
            return
        if self.scripts._batch is not None and not self.scripts._batch.confirm_quit():
            event.ignore()
            return
        if self._script_editor is not None:
            if self._script_editor.running:
                self._script_editor.stop()
            self._script_editor.save_state()
            self._script_editor.hide()
        if self._formula_editor is not None:
            self._formula_editor.save_state()
            self._formula_editor.hide()
        if self._three_d is not None:
            self._three_d.save_state()
            self._three_d.hide()
        if self._mutation is not None:
            self._mutation.close()
        if self._fragments is not None:
            self._fragments.save_state()
            self._fragments.hide()
            self._fragments.shutdown()
        self.recovery.shutdown()
        self.palette.release()
        self.gradient_library.close()
        self.compositor.save_state()
        self.compositor.hide()
        self.render_window.hide()
        self.editor.close()
        self.animation.close()
        self.render_service.stop()
        super().closeEvent(event)
