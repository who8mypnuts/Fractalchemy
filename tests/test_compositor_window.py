"""The Compositor's Qt side: the painted graph, the window, saving, persistence and the render-window buttons."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit, QWidget

from fractalchemy.compositor.images import load_image
from fractalchemy.compositor.io import load_presets
from fractalchemy.compositor.nodes import ADDABLE_KINDS, NODE_KINDS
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
from fractalchemy.ui.compositor import canvas as canvas_module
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
from tests.conftest import mouse_drag, mouse_move, mouse_press, mouse_release, spin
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


def test_holding_ctrl_slides_a_parameter_more_finely(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    _evaluate_now(window)
    track = cells.param_track_rect(cells.node_rect(node), 0)
    start = canvas.world_to_screen(QPointF(track.left() + 2, track.center().y()))
    end = canvas.world_to_screen(QPointF(track.left() + track.width() * 0.8, track.center().y()))

    mouse_press(canvas, start)
    pressed = window.document.graph.nodes[node.id].params["exponent"]
    mouse_move(canvas, end)
    coarse = window.document.graph.nodes[node.id].params["exponent"] - pressed
    mouse_release(canvas, end)

    ctrl = Qt.KeyboardModifier.ControlModifier
    mouse_press(canvas, start, modifiers=ctrl)
    mouse_move(canvas, end, modifiers=ctrl)
    fine = window.document.graph.nodes[node.id].params["exponent"] - pressed
    mouse_release(canvas, end, modifiers=ctrl)

    assert coarse > 0.5
    assert fine == pytest.approx(coarse * canvas_module.FINE_SLIDER, rel=0.2, abs=0.02)


def test_double_clicking_a_value_types_an_exact_number(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("blur")
    _evaluate_now(window)
    value_field = cells.param_value_rect(cells.node_rect(node), 0)
    point = canvas.world_to_screen(value_field.center()).toPoint()
    undo_before = len(window.document._undo)
    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    editor = canvas._param_editor
    assert editor is not None and editor.isVisible()
    assert editor.text() == "0"
    editor.setText("7.5")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert window.document.graph.nodes[node.id].params["radius"] == pytest.approx(7.5)
    assert canvas._param_editor is None
    assert len(window.document._undo) == undo_before + 1


def test_typing_an_out_of_range_value_clamps_it_and_escape_cancels(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    _evaluate_now(window)
    value_field = cells.param_value_rect(cells.node_rect(node), 0)
    point = canvas.world_to_screen(value_field.center()).toPoint()

    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    canvas._param_editor.setText("99")
    QTest.keyClick(canvas._param_editor, Qt.Key.Key_Return)
    assert window.document.graph.nodes[node.id].params["exponent"] == pytest.approx(5.0)

    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    canvas._param_editor.setText("2.5")
    QTest.keyClick(canvas._param_editor, Qt.Key.Key_Escape)
    assert canvas._param_editor is None
    assert window.document.graph.nodes[node.id].params["exponent"] == pytest.approx(5.0)


def test_clicking_a_value_field_opens_the_number_editor_without_jumping_the_slider(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    _evaluate_now(window)
    before = window.document.graph.nodes[node.id].params["exponent"]
    value_field = cells.param_value_rect(cells.node_rect(node), 0)
    point = canvas.world_to_screen(value_field.center())
    mouse_press(canvas, point)
    assert canvas._param_editor is not None and canvas._param_editor.isVisible()
    style = canvas._param_editor.styleSheet()
    assert style.count("{") == 1 and style.count("}") == 1          # a malformed sheet is silently ignored
    mouse_release(canvas, point)
    assert window.document.graph.nodes[node.id].params["exponent"] == pytest.approx(before)
    QTest.keyClick(canvas._param_editor, Qt.Key.Key_Escape)
    assert canvas._param_editor is None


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


def _wire_midpoint(graph, link):
    """The graph-space point halfway along a link's painted path."""
    source = graph.nodes[link.source]
    target = graph.nodes[link.target]
    start = cells.sockets(source, cells.node_rect(source))["output"]
    end = cells.sockets(target, cells.node_rect(target))["input"]
    return cells.painter_path(start, end, max(40.0, abs(end.x() - start.x()) * 0.5)).pointAtPercent(0.5)


def test_the_add_popup_filters_and_adds_the_chosen_node_at_the_pointer(compositor):
    window, _settings = compositor
    canvas = window.canvas
    world = QPointF(360.0, 260.0)
    window._start_add(world)
    menu = window.add_menu
    assert menu.isVisible()
    menu.query.setText("gain")                                          # a parameter label finds its node
    assert menu.kinds() == ["exposure"]
    menu.choose_current()
    node = next(n for n in window.document.graph.nodes.values() if n.kind == "exposure")
    width, height = cells.kind_size("exposure")
    assert node.x == pytest.approx(world.x() - width / 2)
    assert node.y == pytest.approx(world.y() - height / 2)
    assert canvas.selected == node.id


def test_the_empty_add_popup_lists_nodes_under_their_category(compositor):
    window, _settings = compositor
    window._start_add(QPointF(300.0, 240.0))
    menu = window.add_menu
    sections = menu.sections()
    assert [title for title, _keys in sections] == ["SOURCE", "COLOUR", "FILTER", "TRANSFORM", "CHANNELS",
                                                     "MASK", "COMPOSITE", "UTILITY"]
    listed = [key for _title, keys in sections for key in keys]
    assert sorted(listed) == sorted(kind.key for kind in ADDABLE_KINDS)
    assert len(listed) == len(set(listed))                       # every kind exactly once
    for _title, keys in sections:                               # alphabetical inside a group
        titles = [NODE_KINDS[key].title.casefold() for key in keys]
        assert titles == sorted(titles)
    assert menu.list.currentRow() == 1                           # the first kind, not the header


def test_typing_makes_one_ranked_list_and_clearing_groups_again(compositor):
    window, _settings = compositor
    window._start_add(QPointF(300.0, 240.0))
    menu = window.add_menu
    menu.query.setText("blur")
    assert [title for title, _keys in menu.sections()] == [""]    # no headers while searching
    assert "blur" in menu.kinds()
    menu.query.clear()
    assert menu.sections()[0][0] == "SOURCE"
    assert menu.list.currentRow() == 1


def test_arrows_and_enter_skip_the_category_headers(compositor):
    window, _settings = compositor
    window._start_add(QPointF(300.0, 240.0))
    menu = window.add_menu
    sections = menu.sections()
    rows = [menu.list.item(row) for row in range(menu.list.count())]
    last_source = sections[0][1][-1]
    row = next(index for index, item in enumerate(rows)
               if item.data(Qt.ItemDataRole.UserRole) == last_source)
    menu.list.setCurrentRow(row)
    chosen = []
    menu.chosen.connect(chosen.append)
    QTest.keyClick(menu.query, Qt.Key.Key_Down)
    assert menu.list.currentItem().data(Qt.ItemDataRole.UserRole) == sections[1][1][0]   # COLOUR skipped
    QTest.keyClick(menu.query, Qt.Key.Key_Return)
    assert chosen == [sections[1][1][0]]


def test_clicking_a_category_header_adds_nothing(compositor):
    window, _settings = compositor
    window._start_add(QPointF(300.0, 240.0))
    menu = window.add_menu
    chosen = []
    menu.chosen.connect(chosen.append)
    before = menu.list.currentRow()
    header = menu.list.visualItemRect(menu.list.item(0))
    QTest.mouseClick(menu.list.viewport(), Qt.MouseButton.LeftButton, pos=header.center())
    assert chosen == []
    assert menu.list.currentRow() == before                       # the previous kind stays highlighted
    assert menu.list.currentItem().flags() & Qt.ItemFlag.ItemIsSelectable


def test_shift_a_is_the_add_shortcut_and_escape_closes_the_popup(compositor):
    window, _settings = compositor
    assert window.add_action.shortcut().toString() == "Shift+A"
    window.add_action.trigger()
    menu = window.add_menu
    assert menu.isVisible()
    QTest.keyClick(menu.query, Qt.Key.Key_Escape)
    assert not menu.isVisible()


def test_dropping_a_new_node_on_a_wire_splices_it(compositor):
    window, _settings = compositor
    canvas = window.canvas
    exposure, gamma = _chain(window)
    graph = window.document.graph
    link = graph.incoming(gamma.id)
    point = _wire_midpoint(graph, link)
    assert canvas._node_at(point) is None
    node = canvas.add_node_at("contrast", point)
    assert node is not None and node.kind == "contrast"
    assert graph.source_of(node.id) == exposure.id
    assert graph.source_of(gamma.id) == node.id
    assert link not in graph.links and canvas.selected == node.id


def test_dropping_a_new_node_off_a_wire_just_adds_it(compositor):
    window, _settings = compositor
    canvas = window.canvas
    _chain(window)
    node = canvas.add_node_at("blur", QPointF(800.0, 600.0))
    assert node is not None and window.document.graph.source_of(node.id) is None


def test_dragging_an_unwired_node_onto_a_wire_splices_it_as_one_step(compositor):
    window, _settings = compositor
    canvas = window.canvas
    exposure, gamma = _chain(window)
    graph = window.document.graph
    loose = window.document.add_node("contrast", 520, 300)
    canvas.update()
    target = _wire_midpoint(graph, graph.incoming(gamma.id))
    rect = cells.node_rect(loose)
    start = canvas.world_to_screen(QPointF(rect.left() + 30, rect.top() + 12))
    end = canvas.world_to_screen(target)
    undo_before = len(window.document._undo)
    mouse_drag(canvas, start, end)
    assert graph.source_of(loose.id) == exposure.id
    assert graph.source_of(gamma.id) == loose.id
    assert len(window.document._undo) == undo_before + 1                  # the drag and the splice, not two steps


def test_dragging_an_unwired_node_over_a_wire_highlights_the_link(compositor, monkeypatch):
    window, _settings = compositor
    canvas = window.canvas
    _exposure, gamma = _chain(window)
    graph = window.document.graph
    loose = window.document.add_node("contrast", 520, 300)
    canvas.update()
    link = graph.incoming(gamma.id)
    rect = cells.node_rect(loose)
    start = canvas.world_to_screen(QPointF(rect.left() + 30, rect.top() + 12))
    on_wire = canvas.world_to_screen(_wire_midpoint(graph, link))
    away = canvas.world_to_screen(QPointF(800.0, 600.0))
    mouse_press(canvas, start, Qt.MouseButton.LeftButton)
    mouse_move(canvas, on_wire, Qt.MouseButton.LeftButton)
    assert canvas._hover_link == link
    mouse_move(canvas, away, Qt.MouseButton.LeftButton)
    assert canvas._hover_link is None
    mouse_move(canvas, on_wire, Qt.MouseButton.LeftButton)
    assert canvas._hover_link == link
    flags = []
    monkeypatch.setattr(cells, "paint_link", lambda _painter, _source, _target, selected: flags.append(selected))
    canvas._paint_links(object())
    assert flags.count(True) == 1
    mouse_release(canvas, on_wire, Qt.MouseButton.LeftButton)
    assert canvas._hover_link is None


def test_dragging_a_node_that_already_has_an_input_does_not_highlight(compositor):
    window, _settings = compositor
    canvas = window.canvas
    exposure, gamma = _chain(window)
    graph = window.document.graph
    target = canvas.world_to_screen(_wire_midpoint(graph, graph.incoming(gamma.id)))
    rect = cells.node_rect(exposure)
    start = canvas.world_to_screen(QPointF(rect.left() + 30, rect.top() + 12))
    mouse_press(canvas, start, Qt.MouseButton.LeftButton)
    mouse_move(canvas, target, Qt.MouseButton.LeftButton)
    assert canvas._hover_link is None
    mouse_release(canvas, target, Qt.MouseButton.LeftButton)


def test_ctrl_right_drag_cuts_every_crossed_wire_in_one_step(compositor):
    window, _settings = compositor
    canvas = window.canvas
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 140, 320)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    links = list(graph.links)
    assert len(links) == 2
    first, second = (_wire_midpoint(graph, link) for link in links)
    direction = second - first
    start = first - direction * 0.2
    end = second + direction * 0.2
    undo_before = len(window.document._undo)
    _right_drag(canvas, canvas.world_to_screen(start), canvas.world_to_screen(end),
                Qt.KeyboardModifier.ControlModifier)
    assert graph.links == []
    assert len(window.document._undo) == undo_before + 1
    window.document.undo()
    assert len(window.document.graph.links) == 2


def test_the_context_menu_opens_at_the_mouse_not_the_widget_origin(compositor, monkeypatch):
    window, _settings = compositor
    canvas = window.canvas
    captured = []

    class _FakeAction:
        def setEnabled(self, _enabled): pass

    class _FakeMenu:
        def __init__(self, _parent): pass
        def addAction(self, *_args, **_kwargs): return _FakeAction()
        def exec(self, point): captured.append(point)

    monkeypatch.setattr(canvas_module, "QMenu", _FakeMenu)
    local = QPointF(120, 90)
    canvas._context_menu(local)
    assert captured == [canvas.mapToGlobal(local.toPoint())]


def test_plain_right_click_opens_the_menu_and_ctrl_right_defers_it(compositor, monkeypatch):
    window, _settings = compositor
    canvas = window.canvas
    opened = []
    monkeypatch.setattr(canvas, "_context_menu", lambda position: opened.append(QPointF(position)))
    mouse_press(canvas, QPointF(60, 60), Qt.MouseButton.RightButton)
    assert len(opened) == 1
    mouse_release(canvas, QPointF(60, 60), Qt.MouseButton.RightButton)
    opened.clear()
    mouse_press(canvas, QPointF(60, 60), Qt.MouseButton.RightButton, Qt.KeyboardModifier.ControlModifier)
    assert opened == []                                                 # Ctrl+RMB waits for a possible drag
    mouse_release(canvas, QPointF(60, 60), Qt.MouseButton.RightButton, Qt.KeyboardModifier.ControlModifier)
    assert len(opened) == 1                                             # no movement: still the context menu


def test_escape_cancels_a_cut_without_removing_links(compositor):
    window, _settings = compositor
    canvas = window.canvas
    graph = window.document.graph
    links = list(graph.links)
    mouse_press(canvas, QPointF(20, 20), Qt.MouseButton.RightButton, Qt.KeyboardModifier.ControlModifier)
    mouse_move(canvas, QPointF(400, 400), Qt.MouseButton.RightButton, Qt.KeyboardModifier.ControlModifier)
    assert canvas._cutting
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert not canvas._cutting and canvas._right_press is None
    mouse_release(canvas, QPointF(400, 400), Qt.MouseButton.RightButton, Qt.KeyboardModifier.ControlModifier)
    assert graph.links == links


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


def test_switching_the_source_keeps_the_node_setup_and_stores_it_for_the_new_path(compositor, tmp_path):
    window, settings = compositor
    first = _png(tmp_path / "first.png")
    second = _png(tmp_path / "second.png")
    window.open_with_path(first)
    node = window.canvas.add_node("blur")
    gamma = window.canvas.add_node("gamma")
    window.open_with_path(second)
    assert node.id in window.document.graph.nodes and gamma.id in window.document.graph.nodes
    assert window.document.source_path == str(second) and window.document.can_undo
    reopened = CompositorWindow(settings=settings)
    reopened.open_with_path(second)
    assert node.id in reopened.document.graph.nodes                  # the setup followed the new path
    reopened.close()
    window.open_with_path(first)
    assert gamma.id in window.document.graph.nodes                    # the live setup, not the old stored graph


def test_editing_the_path_field_keeps_the_node_setup(compositor, tmp_path):
    window, _settings = compositor
    first = _png(tmp_path / "first.png")
    second = _png(tmp_path / "second.png")
    window.open_with_path(first)
    node = window.canvas.add_node("exposure")
    window.panel.path_edit.setText(str(second))
    window.panel.path_edit.editingFinished.emit()
    assert node.id in window.document.graph.nodes
    assert window._source_path == str(second)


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
class _StubSaveDialog:
    """The save dialog's answers, without showing a window."""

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


def test_saving_writes_png_and_exr_with_the_recipe(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    graph = window.document.graph
    node = window.document.add_node("exposure", 200, 320, {"gain": 1.5})
    window.document.connect(graph.input_node().id, node.id)
    window.document.connect(node.id, graph.viewer_node().id)
    _evaluate_now(window)

    for name in ("composite.png", "composite.tiff", "composite.exr"):
        target = tmp_path / name
        monkeypatch.setattr(window_module, "CompositorSaveDialog",
                            lambda _default, _parent=None, t=target: _StubSaveDialog(t))
        window.save_as()
        assert target.exists() and target.stat().st_size > 0
        embedded = read_embedded_parameters(target, "compositor")
        assert embedded is not None and "Exposure" in embedded and "gain=1.5" in embedded
    assert window.statusBar().currentMessage().startswith("Saved")


def test_save_asks_for_a_name_the_first_time_and_then_reuses_it(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    _evaluate_now(window)
    target = tmp_path / "chosen.png"
    defaults, written = [], []
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda default, _parent=None: defaults.append(default) or _StubSaveDialog(target))
    monkeypatch.setattr(window_module, "save_composite",
                        lambda _composite, path, _fmt, _options, _text: written.append(Path(path)) or Path(path))
    window.save()
    window.save()
    assert len(defaults) == 1 and written == [target, target]          # the second Save never asks again
    assert window._last_saved == target


def test_save_as_writes_versions_and_save_keeps_the_last_one(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    _evaluate_now(window)
    first, second = tmp_path / "v1.png", tmp_path / "v2.png"
    defaults, written = [], []
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda default, _parent=None: defaults.append(default)
                        or _StubSaveDialog(second if len(defaults) == 2 else first))
    monkeypatch.setattr(window_module, "save_composite",
                        lambda _composite, path, _fmt, _options, _text: written.append(Path(path)) or Path(path))
    window.save_as()
    window.save_as()
    assert [Path(value) for value in defaults] == [tmp_path / "source-composited.png", first]
    window.save()
    assert written == [first, second, second]


def test_a_new_source_asks_for_a_destination_again(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "first.png"))
    _evaluate_now(window)
    targets = iter((tmp_path / "first-out.png", tmp_path / "second-out.png"))
    built = []
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda default, _parent=None: built.append(default) or _StubSaveDialog(next(targets)))
    monkeypatch.setattr(window_module, "save_composite",
                        lambda _composite, path, _fmt, _options, _text: Path(path))
    window.save()
    window.open_with_path(_png(tmp_path / "second.png"))
    _evaluate_now(window)
    window.save()
    assert len(built) == 2
    assert window._last_saved == tmp_path / "second-out.png"


def test_the_save_dialog_builds_and_exposes_its_choices(compositor, tmp_path):
    window, _settings = compositor
    dialog = window_module.CompositorSaveDialog(str(tmp_path / "out.exr"), window)
    try:
        assert dialog.path() == tmp_path / "out.exr"
        assert dialog.format_box.currentData() == "exr"
        dialog.quality.setValue(80)
        options = dialog.options()
        assert options.quality == 80 and options.depth == int(dialog.depth.currentData())
    finally:
        dialog.deleteLater()


# --- presets ---------------------------------------------------------------------------------------------------
def test_a_node_setup_can_be_saved_and_loaded_as_a_preset(compositor, monkeypatch, tmp_path):
    window, settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    node = window.canvas.add_node("exposure")
    window.document.set_param(node.id, "gain", 2.0)
    monkeypatch.setattr(window_module.QInputDialog, "getText", lambda *_a, **_k: ("Warm look", True))
    window._save_preset()
    assert "Warm look" in load_presets(settings)

    window.canvas.add_node("gamma")
    window._fill_preset_menu()
    assert "Warm look" in [action.text() for action in window.preset_menu.actions()]
    next(action for action in window.preset_menu.actions() if action.text() == "Warm look").trigger()
    kinds = [n.kind for n in window.document.graph.nodes.values()]
    assert kinds.count("exposure") == 1 and "gamma" not in kinds
    exposure = next(n for n in window.document.graph.nodes.values() if n.kind == "exposure")
    assert exposure.params["gain"] == pytest.approx(2.0)
    assert window.document.can_undo


def test_a_preset_can_be_deleted(compositor, monkeypatch, tmp_path):
    window, settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    window.canvas.add_node("contrast")
    monkeypatch.setattr(window_module.QInputDialog, "getText", lambda *_a, **_k: ("Look", True))
    window._save_preset()
    monkeypatch.setattr(window_module.QInputDialog, "getItem", lambda *_a, **_k: ("Look", True))
    monkeypatch.setattr(window_module.QMessageBox, "question",
                        lambda *_a, **_k: window_module.QMessageBox.StandardButton.Yes)
    window._delete_preset()
    assert load_presets(settings) == {}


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


# --- collapsing nodes -----------------------------------------------------------------------------------------
def test_double_clicking_a_node_title_collapses_and_expands_it(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    expanded = canvas.node_rect(node)
    header = cells.header_rect(expanded)
    point = canvas.world_to_screen(QPointF(header.left() + 30, header.center().y())).toPoint()
    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=point)
    assert canvas.is_collapsed(node.id)
    assert canvas.node_rect(node).height() < expanded.height()
    assert cells.node_rect(node).height() == expanded.height()        # the model has no view state
    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=point)
    assert not canvas.is_collapsed(node.id)
    assert canvas.node_rect(node) == expanded


def test_the_header_arrow_collapses_without_moving_the_node(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("exposure")
    before = (node.x, node.y)
    arrow = cells.collapse_rect(canvas.node_rect(node)).center()
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=canvas.world_to_screen(arrow).toPoint())
    assert canvas.is_collapsed(node.id)
    assert (node.x, node.y) == before
    assert canvas.collapsed_nodes() == {node.id}


def test_a_collapsed_node_keeps_its_sockets_and_an_edit_keeps_it_collapsed(compositor):
    window, _settings = compositor
    canvas = window.canvas
    mix = window.document.add_node("mix", 240, 320)
    canvas.toggle_collapsed(mix.id)
    collapsed_rect = canvas.node_rect(mix)
    for key in ("fg", "bg", "mask"):
        centre = cells.socket_point(mix, collapsed_rect, "input", key, True)
        assert centre is not None and canvas._socket_at(centre) == (mix.id, "input", key)
    output = cells.socket_point(mix, collapsed_rect, "output", "output", True)
    assert output is not None and canvas._socket_at(output) == (mix.id, "output", "output")
    window.document.set_param(mix.id, "factor", 0.5)
    assert canvas.is_collapsed(mix.id)                              # parameters change, the view does not


def test_a_collapsed_node_has_no_parameter_hit_area(compositor):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    track = cells.param_track_rect(cells.node_rect(node), 0)
    canvas.toggle_collapsed(node.id)
    assert cells.param_at(node, canvas.node_rect(node), track.center(), True) is None
    assert cells.param_value_at(node, canvas.node_rect(node), cells.param_value_rect(
        cells.node_rect(node), 0).center(), True) is None


def test_replacing_the_graph_expands_every_node(compositor, tmp_path):
    window, _settings = compositor
    canvas = window.canvas
    node = canvas.add_node("gamma")
    canvas.toggle_collapsed(node.id)
    window.open_with_path(_png(tmp_path / "fresh.png"), keep_graph=False)
    assert canvas.collapsed_nodes() == set()


# --- typed sockets, the properties panel and several viewers ----------------------------------------------------
def test_the_properties_panel_edits_an_enum_parameter_as_one_undo_step(compositor):
    window, _settings = compositor
    canvas = window.canvas
    mix = window.document.add_node("mix", 220, 320)
    canvas.select(mix.id)
    editor = window.properties._editors["blend"]
    undo_before = len(window.document._undo)
    editor.setCurrentText("Screen")
    assert window.document.graph.nodes[mix.id].params["blend"] == "Screen"
    assert len(window.document._undo) == undo_before + 1
    window.document.undo()
    assert window.document.graph.nodes[mix.id].params["blend"] == "Over"
    assert window.properties._editors["blend"].currentText() == "Over"


def test_the_properties_panel_refreshes_its_colour_editor_after_undo(compositor):
    window, _settings = compositor
    shape = window.document.add_node("shape", 200, 300)
    window.canvas.select(shape.id)
    host = window.properties._editors["color"]
    assert host is not None
    line = host.findChild(QLineEdit)
    line.setText("#112233")
    line.editingFinished.emit()
    assert window.document.graph.nodes[shape.id].params["color"] == "#112233"
    window.document.undo()
    assert window.document.graph.nodes[shape.id].params["color"] == "#ffffff"
    assert line.text() == "#ffffff"                                # the panel followed the undo, not the other way


def test_the_properties_panel_shows_every_parameter_including_the_hidden_ones(compositor):
    window, _settings = compositor
    window.canvas.select(window.document.add_node("shape", 200, 300).id)
    panel = window.properties
    assert {"shape", "width", "height", "center_x", "center_y", "feather", "color"} == set(panel._editors)
    assert panel.form_host.isVisible() or not window.isVisible() or panel.isVisible()


def test_socket_hit_testing_names_the_typed_input_under_the_pointer(compositor):
    window, _settings = compositor
    canvas = window.canvas
    mix = window.document.add_node("mix", 220, 320)
    canvas.update()
    centre = cells.socket_point(mix, cells.node_rect(mix), "input", "bg")
    assert centre is not None
    assert canvas._socket_at(centre) == (mix.id, "input", "bg")
    assert cells.socket_at(mix, cells.node_rect(mix), cells.socket_point(mix, cells.node_rect(mix), "output", "output")) \
        == ("output", "output")


def test_dragging_a_wire_onto_a_named_input_connects_that_socket(compositor):
    window, _settings = compositor
    canvas = window.canvas
    graph = window.document.graph
    mix = window.document.add_node("mix", 360, 320)
    canvas.update()
    source = graph.input_node()
    start = cells.socket_point(source, cells.node_rect(source), "output", "output")
    end = cells.socket_point(mix, cells.node_rect(mix), "input", "bg")
    mouse_press(canvas, canvas.world_to_screen(start))
    mouse_move_and_release(canvas, canvas.world_to_screen(end))
    link = graph.incoming(mix.id, "bg")
    assert link is not None and link.source == source.id and link.source_socket == "output"
    assert graph.incoming(mix.id, "fg") is None


def test_an_incompatible_socket_drop_is_refused_with_a_reason(compositor):
    window, _settings = compositor
    canvas = window.canvas
    graph = window.document.graph
    separate = window.document.add_node("separate_rgba", 180, 320)
    displace = window.document.add_node("displace", 480, 320)
    canvas.update()
    start = cells.socket_point(separate, cells.node_rect(separate), "output", "a")       # a matte
    end = cells.socket_point(displace, cells.node_rect(displace), "input", "vector")     # a vector
    messages = []
    canvas.status.connect(messages.append)
    mouse_press(canvas, canvas.world_to_screen(start))
    mouse_move_and_release(canvas, canvas.world_to_screen(end))
    assert graph.incoming(displace.id, "vector") is None
    assert "cannot connect" in messages[-1]


def test_a_multi_port_node_is_not_spliced_into_a_wire(compositor):
    window, _settings = compositor
    canvas = window.canvas
    exposure, gamma = _chain(window)
    graph = window.document.graph
    link = graph.incoming(gamma.id)
    point = _wire_midpoint(graph, link)
    node = canvas.add_node_at("mix", point)
    assert node is not None and node.kind == "mix"                 # added beside the wire, not into it
    assert graph.incoming(gamma.id) == link                        # the wire was left alone
    assert graph.source_of(node.id) is None


def test_add_viewer_feeds_a_new_output_from_the_selection_and_evaluates_both(compositor, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    canvas = window.canvas
    exposure, _gamma = _chain(window)
    canvas.select(exposure.id)
    window.add_viewer_action.trigger()
    graph = window.document.graph
    viewers = graph.viewer_nodes()
    assert len(viewers) == 2
    extra = viewers[1]
    assert window.active_viewer().id == extra.id
    assert graph.incoming(extra.id).source == exposure.id
    _evaluate_now(window)
    assert set(canvas._viewer_images) == {viewer.id for viewer in viewers}
    assert all(not image.isNull() for image in canvas._viewer_images.values())
    assert window.composite is not None


def test_selecting_an_output_makes_its_composite_the_one_that_saves(compositor, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png", 64))
    graph = window.document.graph
    white = window.document.add_node("color", 240, 360, {"color": "#ffffff"})
    extra = window.document.add_node("viewer", 520, 360)
    window.document.connect(white.id, extra.id, "output", "input")
    _evaluate_now(window)
    primary = graph.viewer_node()
    window.canvas.select(primary.id)
    before = window.composite
    window.canvas.select(extra.id)
    after = window.composite
    assert before is not None and after is not None
    assert before[0, 0, 0] == pytest.approx(0.05127, abs=1e-3)       # the linearised source
    assert after[0, 0, :3] == pytest.approx([1.0, 1.0, 1.0])        # the white Colour node
    assert "Output" in window.panel.composite_facts.text()


def test_the_last_viewer_cannot_be_deleted_but_an_extra_one_can(compositor):
    window, _settings = compositor
    canvas = window.canvas
    extra = window.document.add_node("viewer", 700, 400)
    canvas.select(extra.id)
    canvas.delete_selected()
    assert extra.id not in window.document.graph.nodes
    messages = []
    canvas.status.connect(messages.append)
    canvas.select(window.document.graph.viewer_node().id)
    canvas.delete_selected()
    assert window.document.graph.viewer_node() is not None and "cannot be deleted" in messages[-1]


# --- helpers ----------------------------------------------------------------------------------------------------
def mouse_move_and_release(canvas, end) -> None:
    """Release a link drag at `end` after a move (the press is sent by the test)."""
    mouse_move(canvas, end, Qt.MouseButton.LeftButton)
    mouse_release(canvas, end, Qt.MouseButton.LeftButton)


def _right_drag(canvas, start, end, modifiers=None) -> None:
    """Press, move and release the right button (the cut gesture)."""
    button = Qt.MouseButton.RightButton
    mouse_press(canvas, start, button, modifiers)
    mouse_move(canvas, start + (end - start) * 0.5, button, modifiers)
    mouse_move(canvas, end, button, modifiers)
    mouse_release(canvas, end, button, modifiers)
