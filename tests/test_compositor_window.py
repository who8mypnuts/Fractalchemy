"""The Compositor's Qt side: the painted graph, the window, saving, persistence and the render-window buttons."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QDialog, QWidget

from fractalchemy.compositor.images import load_image
from fractalchemy.fragments.animation import AnimationSettings
from fractalchemy.fragments.gl.final import FragFinalResult
from fractalchemy.fragments.gl.final_job import FragOutcome
from fractalchemy.render.exr import write_exr
from fractalchemy.render.final_engine import FinalResult
from fractalchemy.render.final_service import FinalOutcome
from fractalchemy.render.output import SaveOptions, format_for_path, read_embedded_parameters
from fractalchemy.ui.animation_document import AnimationDocument
from fractalchemy.ui.animation_render_window import AnimationRenderWindow
from fractalchemy.ui.compositor import CompositorWindow
from fractalchemy.ui.compositor import nodes as cells
from fractalchemy.ui.compositor import window as window_module
from fractalchemy.ui.fractal_document import FractalDocument
from fractalchemy.ui.fragments.render_window import FragRenderWindow
from fractalchemy.ui.render_window import RenderWindow
from fractalchemy.ui.three_d.document import Scene3DDocument
from fractalchemy.ui.three_d.render_window import SolidOutcome, SolidRenderWindow
from fractalchemy.scene3d.model import Scene3D
from fractalchemy.themes import catalog
from fractalchemy.widgets.theming import theme_color, theme_manager
from tests.conftest import mouse_drag, mouse_press, mouse_release, spin
from tests.test_render import sierpinski


def _png(path: Path, value: int = 128, size: tuple[int, int] = (80, 64)) -> Path:
    width, height = size
    Image.fromarray(np.full((height, width, 4), value, np.uint8), "RGBA").save(path)
    return path


@pytest.fixture
def compositor(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    window = CompositorWindow(settings=settings)
    window.show()
    qapp.processEvents()
    yield window, settings
    window.close()


def _evaluate_now(window: CompositorWindow) -> None:
    window._timer.stop()
    window._evaluate()


# --- the canvas ------------------------------------------------------------------------------------------------
def test_opening_a_source_sets_the_input_and_shows_the_composite(compositor, tmp_path):
    window, _settings = compositor
    source = _png(tmp_path / "source.png", 128, (80, 64))
    window.open_with_path(source)
    _evaluate_now(window)
    assert window.image is not None and window.image.size_text == "80 × 64"
    assert window.image.alpha == "straight" and not window.image.linear
    assert window.canvas._path == str(source) and window.panel.path_edit.text() == str(source)
    assert window.composite is not None and window.composite.shape == (64, 80, 4)
    assert not window.canvas._viewer_image.isNull()
    assert "source.png" in window.windowTitle()


def test_dragging_a_node_is_one_undo_step(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("exposure")
    _evaluate_now(window)
    original = (node.x, node.y)
    rect = cells.node_rect(node)
    start = canvas.world_to_screen(QPointF(rect.left() + 30, rect.top() + 12))
    undo_before = len(window.document._undo)
    mouse_drag(canvas, start, start + QPointF(48, 32))
    moved = window.document.graph.nodes[node.id]
    assert (moved.x, moved.y) != original
    assert len(window.document._undo) == undo_before + 1                 # the whole drag, not each mouse move
    window.document.undo()
    back = window.document.graph.nodes[node.id]
    assert (back.x, back.y) == original


def test_a_slider_sweep_is_one_undo_step(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    _evaluate_now(window)
    track = cells.param_track_rect(cells.node_rect(node), 0)
    start = canvas.world_to_screen(QPointF(track.left() + 2, track.center().y()))
    end = canvas.world_to_screen(QPointF(track.left() + track.width() * 0.8, track.center().y()))
    undo_before = len(window.document._undo)
    mouse_drag(canvas, start, end)
    assert window.document.graph.nodes[node.id].params["exponent"] != pytest.approx(1.0)
    assert len(window.document._undo) == undo_before + 1


def test_add_duplicate_and_delete_from_the_canvas(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    canvas.select(node.id)
    canvas.duplicate_selected()
    assert sum(1 for n in window.document.graph.nodes.values() if n.kind == "gamma") == 2
    canvas.select(node.id)
    canvas.delete_selected()
    assert node.id not in window.document.graph.nodes
    messages = []
    canvas.status.connect(messages.append)
    input_node = window.document.graph.input_node()
    canvas.select(input_node.id)
    canvas.delete_selected()
    assert input_node.id in window.document.graph.nodes and "cannot be deleted" in messages[-1]


def _chain(window: CompositorWindow):
    """input → exposure → gamma → viewer, returning the two new nodes."""
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 140, 320)
    gamma = window.document.add_node("gamma", 140, 440)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, gamma.id)
    window.document.connect(gamma.id, graph.viewer_node().id)
    window.canvas.update()
    return exposure, gamma


def test_rewiring_drags_from_a_socket_and_a_cycle_is_refused(compositor):
    window, _settings = compositor
    canvas = window.canvas
    exposure, gamma = _chain(window)
    graph = window.document.graph
    messages: list[str] = []
    canvas.status.connect(messages.append)
    endpoints = cells.sockets(gamma, cells.node_rect(gamma))
    target = cells.node_rect(exposure).center()
    mouse_press(canvas, canvas.world_to_screen(endpoints["output"]))
    mouse_move_and_release(canvas, canvas.world_to_screen(target))
    assert graph.source_of(gamma.id) == exposure.id                      # unchanged: gamma → exposure would cycle
    assert any("cycle" in message for message in messages)


def test_rewiring_the_input_replaces_an_existing_link(compositor):
    window, _settings = compositor
    canvas = window.canvas
    exposure, gamma = _chain(window)
    graph = window.document.graph
    source = cells.sockets(graph.input_node(), cells.node_rect(graph.input_node()))["output"]
    target = cells.node_rect(gamma).center()
    mouse_press(canvas, canvas.world_to_screen(source))
    mouse_move_and_release(canvas, canvas.world_to_screen(target))
    assert graph.source_of(gamma.id) == graph.input_node().id
    assert len([link for link in graph.links if link.target == gamma.id]) == 1


def test_panning_and_zooming_move_the_view(compositor):
    window, _settings = compositor
    canvas = window.canvas
    canvas.resize(640, 420)
    canvas.show()
    offset = QPointF(canvas._offset)
    mouse_drag(canvas, QPointF(500, 380), QPointF(540, 400))
    assert canvas._offset != offset
    before = canvas._scale
    event = QWheelEvent(QPointF(200, 160), QPointF(200, 160), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    canvas.wheelEvent(event)
    assert canvas._scale > before


def test_a_graph_is_stored_per_source_and_reopening_restores_it(compositor, tmp_path):
    window, _settings = compositor
    first = _png(tmp_path / "first.png")
    second = _png(tmp_path / "second.png")
    window.open_with_path(first)
    node = window.canvas.add_node("blur")
    window.open_with_path(second)
    assert node.id not in window.document.graph.nodes
    window.open_with_path(first)
    assert node.id in window.document.graph.nodes
    assert window.document.graph.nodes[node.id].params["radius"] == 0.0


def test_a_graph_is_restored_after_the_window_closes(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    source = _png(tmp_path / "kept.png")
    first = CompositorWindow(settings=settings)
    first.open_with_path(source)
    node = first.canvas.add_node("saturation")
    first.close()
    second = CompositorWindow(settings=settings)
    second.open_with_path(source)
    assert node.id in second.document.graph.nodes and second.document.graph.nodes[node.id].kind == "saturation"
    second.close()


# --- the window ------------------------------------------------------------------------------------------------
def test_saving_writes_png_and_exr_with_the_recipe(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    graph = window.document.graph
    node = window.document.add_node("exposure", 200, 320, {"gain": 1.5})
    window.document.connect(graph.input_node().id, node.id)
    window.document.connect(node.id, graph.viewer_node().id)
    _evaluate_now(window)

    class _StubDialog:
        def __init__(self, path):
            self._path = Path(path)

        def exec(self):
            return QDialog.DialogCode.Accepted

        def path(self):
            return self._path

        def selected_format(self):
            return format_for_path(self._path)

        def options(self):
            return SaveOptions(depth=16)

    for name in ("composite.png", "composite.tiff", "composite.exr"):
        target = tmp_path / name
        monkeypatch.setattr(window_module, "CompositorSaveDialog", lambda _default, _parent=None, t=target: _StubDialog(t))
        window.save()
        assert target.exists() and target.stat().st_size > 0
        embedded = read_embedded_parameters(target, "compositor")
        assert embedded is not None and "Exposure" in embedded and "gain=1.5" in embedded
    assert window.statusBar().currentMessage().startswith("Saved")


def test_a_theme_change_recolours_without_losing_the_source(compositor, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    facts = window.panel.source_facts.text()
    manager = theme_manager()
    try:
        manager.apply("Nord", persist=False)
        window.canvas.repaint()
        assert theme_color("canvas_bg").isValid()
        assert window.panel.source_facts.text() == facts and "80 × 64" in facts
    finally:
        manager.apply(catalog.SYSTEM, persist=False)


def test_an_unreadable_source_says_so_and_keeps_the_graph(compositor, tmp_path):
    window, _settings = compositor
    window.open_with_path(tmp_path / "missing.png")
    _evaluate_now(window)
    assert window.composite is None and "missing.png" in window.panel.source_facts.text()
    assert window.document.graph.validate() == []


# --- render-window hand-off (phase 1: Render Image) ------------------------------------------------------------
def _host(qapp, compositor):
    host = QWidget()
    host.compositor = compositor
    return host


def test_the_render_window_button_is_enabled_only_for_the_current_fractal(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "render.ini"), QSettings.Format.IniFormat)
    compositor = CompositorWindow(settings=settings)
    document = FractalDocument()
    window = RenderWindow(document, settings=settings, compositor=compositor)
    assert not window.compositor_button.isEnabled()
    document.replace(sierpinski())
    assert not window.compositor_button.isEnabled()
    rendered = _png(tmp_path / "gasket.png")
    window._render_revision = window._flame_revision
    window._on_succeeded(FinalOutcome(FinalResult(np.zeros((2, 2, 4), np.uint16), True, 1.0, 1000, "cpu"), rendered))
    assert window.compositor_button.isEnabled()
    window.compositor_button.click()
    assert compositor._source_path == str(rendered) and compositor.image is not None
    document.replace(sierpinski())
    assert window.last_outcome is None and not window.compositor_button.isEnabled()
    window.close()
    compositor.close()


def test_an_exr_render_carries_its_facts_into_the_compositor(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "render.ini"), QSettings.Format.IniFormat)
    compositor = CompositorWindow(settings=settings)
    document = FractalDocument()
    window = RenderWindow(document, settings=settings, compositor=compositor)
    document.replace(sierpinski())
    rendered = tmp_path / "gasket.exr"
    write_exr(rendered, {"R": np.full((2, 2), 0.25, np.float32), "G": np.full((2, 2), 0.25, np.float32),
                         "B": np.full((2, 2), 0.25, np.float32), "A": np.full((2, 2), 0.5, np.float32)},
              {"fractalchemy:colorspace": "linear Rec.709 / sRGB primaries", "fractalchemy:alpha": "associated (premultiplied)"})
    window._render_revision = window._flame_revision
    window._on_succeeded(FinalOutcome(FinalResult(np.zeros((2, 2, 4), np.uint16), True, 1.0, 1000, "cpu"), rendered))
    window.compositor_button.click()
    loaded = load_image(rendered)
    assert compositor.image is not None and compositor.image.linear
    assert compositor.image.pixels[0, 0, 0] == pytest.approx(loaded.pixels[0, 0, 0])
    assert "linear" in compositor.panel.source_facts.text() and "unpremultiplied" in compositor.panel.source_facts.text()
    window.close()
    compositor.close()


# --- phase 2: the other render windows and the main window ------------------------------------------------------
def test_the_animation_window_uses_the_last_existing_frame(compositor, qapp, tmp_path):
    frame = _png(tmp_path / "frame.00001.png")
    host = _host(qapp, compositor[0])
    window = AnimationRenderWindow(AnimationDocument(), host,
                                   QSettings(str(tmp_path / "anim.ini"), QSettings.Format.IniFormat))
    window._on_succeeded(_outcome_with_frames([tmp_path / "gone.00000.png", frame]))
    assert window.compositor_button.isEnabled()
    window.compositor_button.click()
    assert compositor[0]._source_path == str(frame)
    window._on_succeeded(_outcome_with_frames([tmp_path / "gone.00000.png"]))
    assert not window.compositor_button.isEnabled()                    # a video deleted the frames
    window.close()


def _outcome_with_frames(frames):
    from fractalchemy.animation.render_job import AnimationOutcome
    return AnimationOutcome(frames=list(frames))


def test_the_3d_window_uses_the_saved_image_and_forgets_a_new_scene(compositor, qapp, tmp_path):
    saved = _png(tmp_path / "scene.png")
    document = Scene3DDocument()
    host = _host(qapp, compositor[0])
    window = SolidRenderWindow(document, host,
                               QSettings(str(tmp_path / "3d.ini"), QSettings.Format.IniFormat), prefer_gpu=False)
    window._on_succeeded(SolidOutcome(image=np.zeros((2, 2, 4), np.uint8), path=saved, complete=True, seconds=1.0,
                                      samples=10, engine="cpu"))
    assert window.compositor_button.isEnabled()
    window.compositor_button.click()
    assert compositor[0]._source_path == str(saved)
    document.replace(Scene3D())
    assert window.last_outcome is None and not window.compositor_button.isEnabled()
    window.close()


def test_the_fragment_window_uses_the_saved_image(compositor, qapp, tmp_path):
    saved = _png(tmp_path / "fragment.png")
    host = _host(qapp, compositor[0])
    window = FragRenderWindow(lambda: None, lambda: AnimationSettings(), lambda: None, host,
                              QSettings(str(tmp_path / "frag.ini"), QSettings.Format.IniFormat))
    outcome = FragOutcome(result=FragFinalResult(complete=True, seconds=1.0, samples=10, engine="cpu"), path=saved)
    window._on_succeeded(outcome)
    assert window.compositor_button.isEnabled()
    window.compositor_button.click()
    assert compositor[0]._source_path == str(saved)
    window.close()


def test_the_toolbar_and_windows_menu_reach_the_compositor(main_window_factory, tmp_path):
    win = main_window_factory(cheap_renders=True)
    assert win.compositor is not None and win.render_window.compositor is win.compositor
    assert win.actionCompositor.shortcut().toString() == "Ctrl+Alt+1"
    assert win.actionCompositor in win.menuWindows.actions()
    assert win.actionCompositor in win.toolBar.actions()
    assert not win.compositor.isVisible()
    win.actionCompositor.trigger()
    spin(20)
    assert win.compositor.isVisible()
    assert win.compositor.document.source_path == "" and win.compositor.document.graph.input_node() is not None
    node = win.compositor.canvas.add_node("gamma")
    assert node.id in win.compositor.document.graph.nodes              # a default graph works before any render
    source = _png(tmp_path / "previous.png")
    win.compositor.panel.path_edit.setText(str(source))
    win.compositor.panel.path_edit.editingFinished.emit()
    assert win.compositor._source_path == str(source) and win.compositor.image is not None
    win.compositor.hide()


def test_quitting_hides_the_compositor_and_keeps_its_graph(main_window_factory, tmp_path):
    win = main_window_factory(cheap_renders=True)
    win.show_compositor()
    source = _png(tmp_path / "kept.png")
    win.compositor.open_with_path(source)
    win.compositor.canvas.add_node("contrast")
    win.close()
    assert not win.compositor.isVisible()
    assert len(win.compositor.document.graph.nodes) == 3                  # input + contrast + viewer


# --- helpers ----------------------------------------------------------------------------------------------------
def mouse_move_and_release(canvas, end) -> None:
    """Release a link drag at `end` after a move (the press is sent by the test)."""
    from tests.conftest import mouse_move
    mouse_move(canvas, end, Qt.MouseButton.LeftButton)
    mouse_release(canvas, end, Qt.MouseButton.LeftButton)
