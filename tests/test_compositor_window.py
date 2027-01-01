"""The Compositor's Qt side: the painted graph, the window, saving, persistence and the render-window buttons."""

import json
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSettings, QTimer, Qt
from PySide6.QtGui import QImage, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit, QSpinBox, QWidget

from fractalchemy.compositor import (CompositorGraph, EffectFragment, GraphNode, Link, builtin_effects,
                                     evaluate, io as io_module, parse_graph_strict)
from fractalchemy.compositor import nodes as node_module
from fractalchemy.compositor.colour import to_display_rgba8, to_display_uint16
from fractalchemy.compositor.diagnostics import EvaluationDiagnostic
from fractalchemy.compositor.images import load_image
from fractalchemy.compositor.io import (DISPLAY_TRANSFORM_KEY, load_display_transform, load_graph, load_presets,
                                        read_embedded_graph, save_display_transform)
from fractalchemy.compositor.nodes import ADDABLE_KINDS, NODE_KINDS, default_params
from fractalchemy.fragments.animation import AnimationSettings
from fractalchemy.fragments.gl.final import FragFinalResult
from fractalchemy.fragments.gl.final_job import FragOutcome
from fractalchemy.render.exr import read_exr_attributes, write_exr
from fractalchemy.render.final_engine import FinalResult
from fractalchemy.render.final_service import FinalOutcome
from fractalchemy.render.final_settings import FinalRenderSettings
from fractalchemy.render.output import (SaveOptions, format_for_path, output_format,
                                        read_embedded_graph_json, read_embedded_parameters, save_image)
from fractalchemy.solid.hdri import read_exr_planes
from fractalchemy.ui.animation_document import AnimationDocument
from fractalchemy.ui.animation_render_window import AnimationRenderWindow
from fractalchemy.ui.compositor import CompositorWindow
from fractalchemy.ui.compositor import canvas as canvas_module
from fractalchemy.ui.compositor import nodes as cells
from fractalchemy.ui.compositor import save_dialog as save_dialog_module
from fractalchemy.ui.compositor import window as window_module
from fractalchemy.ui.fractal_document import FractalDocument
from fractalchemy.ui.fragments.render_window import FragRenderWindow
from fractalchemy.ui.render_output_panel import OutputPanel
from fractalchemy.ui.render_window import RenderWindow
from fractalchemy.ui.three_d.document import Scene3DDocument
from fractalchemy.ui.three_d.render_window import SolidOutcome, SolidRenderWindow
from fractalchemy.scene3d.model import Scene3D
from fractalchemy.themes import catalog
from fractalchemy.widgets.images import rgba_to_qimage
from fractalchemy.widgets.theming import theme_color, theme_manager
from tests.conftest import mouse_drag, mouse_move, mouse_press, mouse_release, spin
from tests.test_compositor_colour import old_to_display_uint16
from tests.test_final_render import _read_png16 as read_png16
from tests.test_render import sierpinski


def _png(path: Path, value: int = 128, size: tuple[int, int] = (80, 64)) -> Path:
    width, height = size
    Image.fromarray(np.full((height, width, 4), value, np.uint8), "RGBA").save(path)
    return path


def _png8(path: Path, rgba: tuple[int, int, int, int], size: tuple[int, int] = (16, 16)) -> Path:
    """A PNG filled with one exact RGBA byte value (unlike `_png`, the channels may differ)."""
    width, height = size
    Image.fromarray(np.tile(np.array(rgba, dtype=np.uint8), (height, width, 1)), "RGBA").save(path)
    return path


write_png8 = _png8


def _qimage_rgba(image: QImage) -> np.ndarray:
    """A QImage's pixels as an `(H, W, 4)` uint8 array, for byte-for-byte preview comparisons."""
    converted = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(converted.constBits(), dtype=np.uint8).copy().reshape(converted.height(), converted.width(), 4)


@pytest.fixture
def compositor(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    window = CompositorWindow(settings=settings)
    window.show()
    qapp.processEvents()
    yield window, settings
    window.close()





# --- the canvas ------------------------------------------------------------------------------------------------
def test_opening_a_source_sets_the_input_and_shows_the_composite(compositor, tmp_path):
    window, _settings = compositor
    source = _png(tmp_path / "source.png", 128, (80, 64))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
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
    assert window.wait_for_evaluation(5.0)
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
    assert window.wait_for_evaluation(5.0)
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
    assert window.wait_for_evaluation(5.0)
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
    assert window.wait_for_evaluation(5.0)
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
    assert window.wait_for_evaluation(5.0)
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
    assert window.wait_for_evaluation(5.0)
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
    """WP4-6 ledger: the node setup still follows the new path, but the switch now clears the history.

    The old `can_undo` assertion asserted the superseded history-retention behaviour; see the WP4-6
    entry in `plans/compositor-tasks.md`.
    """
    window, settings = compositor
    first = _png(tmp_path / "first.png")
    second = _png(tmp_path / "second.png")
    window.open_with_path(first)
    node = window.canvas.add_node("blur")
    gamma = window.canvas.add_node("gamma")
    window.open_with_path(second)
    assert node.id in window.document.graph.nodes and gamma.id in window.document.graph.nodes
    assert window.document.source_path == str(second)
    assert not window.document.can_undo and not window.document.can_redo   # the switch clears history (WP4-6)
    reopened = CompositorWindow(settings=settings)
    reopened.open_with_path(second)
    assert node.id in reopened.document.graph.nodes                  # the setup followed the new path
    reopened.close()
    window.open_with_path(first)
    assert gamma.id in window.document.graph.nodes                    # the live setup, not the old stored graph


# --- WP4-6: a source switch starts a fresh edit session ------------------------------------------------------------
def test_window_source_switch_keeps_setup_disables_undo_and_cannot_restore_old_edits(compositor, tmp_path):
    window, settings = compositor
    first = _png(tmp_path / "first.png")
    second = _png(tmp_path / "second.png")
    window.open_with_path(first)
    exposure = window.document.add_node("exposure", 220, 120)
    window.document.set_param(exposure.id, "gain", 2.5)
    assert window.wait_for_evaluation(5.0)
    assert window.document.can_undo

    window.open_with_path(second, keep_graph=True)
    assert exposure.id in window.document.graph.nodes                 # the setup is kept
    assert window.document.graph.nodes[exposure.id].params["gain"] == pytest.approx(2.5)
    assert not window.undo_action.isEnabled() and not window.redo_action.isEnabled()
    assert window.document.undo() is False                            # old-source edits cannot be restored
    assert window.document.redo() is False
    assert window.document.graph.nodes[exposure.id].params["gain"] == pytest.approx(2.5)

    # The live setup was stored under the new path; the old path's entry is neither deleted nor clobbered.
    assert load_graph(settings, str(second)).to_dict() == window.document.graph.to_dict()
    assert exposure.id in load_graph(settings, str(first)).nodes      # edits had persisted under A before the switch


def test_fresh_open_without_keep_graph_still_resets_graph_and_history(compositor, tmp_path):
    window, settings = compositor
    first = _png(tmp_path / "first.png")
    second = _png(tmp_path / "second.png")
    window.open_with_path(first)
    exposure = window.document.add_node("exposure", 220, 120)
    assert window.document.can_undo
    window.set_frame(5)
    assert window.wait_for_evaluation(5.0)

    # B gets its own stored graph from an earlier session.
    earlier = CompositorWindow(settings=settings)
    earlier.open_with_path(second)
    marker = earlier.document.add_node("invert", 100, 100)
    earlier.close()

    window.open_with_path(second, keep_graph=False)        # fresh load for B: its stored graph wins
    assert marker.id in window.document.graph.nodes
    assert exposure.id not in window.document.graph.nodes
    assert not window.document.can_undo and not window.document.can_redo
    assert window.document.source_path == str(second)
    assert window.frame == 0 and window.frame_spin.value() == 0       # the frame reset comes with the new source
    assert window.document.graph.to_dict() == load_graph(settings, str(second)).to_dict()
    assert exposure.id in load_graph(settings, str(first)).nodes      # A's stored setup is untouched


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

    def __init__(self, path, options: SaveOptions | None = None):
        self._path = Path(path)
        self._options = options

    def exec(self):
        return QDialog.DialogCode.Accepted

    def path(self):
        return self._path

    def selected_format(self):
        return format_for_path(self._path)

    def options(self):
        return self._options if self._options is not None else SaveOptions(depth=16)


def test_saving_writes_png_and_exr_with_the_recipe(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    graph = window.document.graph
    node = window.document.add_node("exposure", 200, 320, {"gain": 1.5})
    window.document.connect(graph.input_node().id, node.id)
    window.document.connect(node.id, graph.viewer_node().id)
    assert window.wait_for_evaluation(5.0)

    for name in ("composite.png", "composite.tiff", "composite.exr"):
        target = tmp_path / name
        monkeypatch.setattr(window_module, "CompositorSaveDialog",
                            lambda _default, _parent=None, t=target: _StubSaveDialog(t))
        window.save_as()
        assert target.exists() and target.stat().st_size > 0
        embedded = read_embedded_parameters(target, "compositor")
        assert embedded is not None and "Exposure" in embedded and "gain=1.5" in embedded
    assert window.statusBar().currentMessage().startswith("Saved")

    # the EXR keeps the scene-linear composite (no uint16 round trip, no display-referred claim)
    from fractalchemy.render.exr import read_exr_attributes, srgb_to_linear
    from fractalchemy.solid.hdri import read_exr_planes
    attrs = read_exr_attributes(tmp_path / "composite.exr")
    assert attrs["fractalchemy:colorspace"] == "linear Rec.709 / sRGB primaries; scene-linear float values"
    assert attrs["fractalchemy:recipe"] == read_embedded_parameters(tmp_path / "composite.exr", "compositor")
    planes = read_exr_planes(tmp_path / "composite.exr")
    assert "A" not in planes                                   # not transparent: no alpha channel
    expected = float(srgb_to_linear(np.float32(128 / 255.0))) * 1.5
    np.testing.assert_allclose(planes["R"], expected, rtol=1e-3, atol=1e-6)



def test_save_composite_embeds_graph_json_for_compositor_saves(compositor, monkeypatch, tmp_path):
    """WP6-2: direct save_composite and window._write embed the v3 graph JSON on LDR and linear saves."""
    import json

    composite = np.full((2, 2, 4), (0.5, 0.25, 0.125, 1.0), dtype=np.float32)
    recipe_text = "Fractalchemy compositor recipe\n- Exposure: gain=1.5\n"
    graph = CompositorGraph.default()
    graph.title = "Café -- 東京"
    assert graph.validate() == []
    graph_json = json.dumps(graph.to_dict(), sort_keys=True, ensure_ascii=True)

    # direct calls: graph_json embeds alongside the recipe on PNG / EXR / SVG, and the default embeds none
    for key, filename, depth in (("png", "direct.png", 16), ("exr", "direct.exr", 32), ("svg", "direct.svg", 8)):
        path = tmp_path / filename
        fmt = output_format(key)
        options = SaveOptions(depth=depth)
        assert save_dialog_module.save_composite(composite, path, fmt, options, recipe_text,
                                                 graph_json=graph_json) == path
        raw = read_embedded_graph_json(path)
        assert raw == (graph_json.replace("-", "\\u002d") if key == "svg" else graph_json)
        assert parse_graph_strict(raw).to_dict() == graph.to_dict()
        assert read_embedded_parameters(path, "compositor") == recipe_text
        recovered, error = read_embedded_graph(path)
        assert error is None and recovered is not None and recovered.to_dict() == graph.to_dict()

        bare = tmp_path / f"bare.{key}"
        save_dialog_module.save_composite(composite, bare, fmt, options, recipe_text)
        assert read_embedded_graph_json(bare) is None
        assert read_embedded_parameters(bare, "compositor") == recipe_text

    # window._write forwards exactly six positional args plus the exact graph_json keyword
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    node = window.document.add_node("exposure", 200, 320, {"gain": 1.5})
    window.document.connect(window.document.graph.input_node().id, node.id)
    window.document.connect(node.id, window.document.graph.viewer_node().id)
    window.document.graph.title = "Café -- 東京"
    assert window.wait_for_evaluation(5.0)
    expected_window_json = json.dumps(window.document.graph.to_dict(), sort_keys=True, ensure_ascii=True)
    calls = []

    def fake_save_composite(*args, **kwargs):
        calls.append((args, kwargs))
        return Path(args[1])

    monkeypatch.setattr(window_module, "save_composite", fake_save_composite)
    window._write(tmp_path / "forward.png", output_format("png"), SaveOptions(depth=16))
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert len(args) == 6
    assert args[1] == tmp_path / "forward.png" and args[2].key == "png" and args[3].depth == 16
    assert kwargs == {"graph_json": expected_window_json}
    assert parse_graph_strict(kwargs["graph_json"]).to_dict() == window.document.graph.to_dict()

    # window save paths (LDR PNG/SVG and linear EXR) embed graph and recipe on disk
    monkeypatch.undo()
    for key, filename, options in (("png", "window.png", SaveOptions(depth=16)),
                                   ("exr", "window.exr", SaveOptions(depth=32)),
                                   ("svg", "window.svg", SaveOptions(quality=95))):
        target = tmp_path / filename
        monkeypatch.setattr(window_module, "CompositorSaveDialog",
                            lambda _default, _parent=None, t=target, o=options: _StubSaveDialog(t, o))
        window.save_as()
        assert target.exists()
        raw = read_embedded_graph_json(target)
        assert raw == (expected_window_json.replace("-", "\\u002d") if key == "svg" else expected_window_json)
        assert parse_graph_strict(raw).to_dict() == window.document.graph.to_dict()
        assert "Exposure" in read_embedded_parameters(target, "compositor")
        assert "gain=1.5" in read_embedded_parameters(target, "compositor")
        recovered, error = read_embedded_graph(target)
        assert error is None and recovered is not None and recovered.to_dict() == window.document.graph.to_dict()


def test_save_asks_for_a_name_the_first_time_and_then_reuses_it(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    assert window.wait_for_evaluation(5.0)
    target = tmp_path / "chosen.png"
    defaults, written = [], []
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda default, _parent=None: defaults.append(default) or _StubSaveDialog(target))
    monkeypatch.setattr(window_module, "save_composite",
                        lambda _composite, path, _fmt, _options, _text, _display_transform="srgb", **_kwargs:
                        written.append(Path(path)) or Path(path))
    window.save()
    window.save()
    assert len(defaults) == 1 and written == [target, target]          # the second Save never asks again
    assert window._last_saved == target


def test_save_as_writes_versions_and_save_keeps_the_last_one(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    assert window.wait_for_evaluation(5.0)
    first, second = tmp_path / "v1.png", tmp_path / "v2.png"
    defaults, written = [], []
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda default, _parent=None: defaults.append(default)
                        or _StubSaveDialog(second if len(defaults) == 2 else first))
    monkeypatch.setattr(window_module, "save_composite",
                        lambda _composite, path, _fmt, _options, _text, _display_transform="srgb", **_kwargs:
                        written.append(Path(path)) or Path(path))
    window.save_as()
    window.save_as()
    assert [Path(value) for value in defaults] == [tmp_path / "source-composited.png", first]
    window.save()
    assert written == [first, second, second]


def test_a_new_source_asks_for_a_destination_again(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "first.png"))
    assert window.wait_for_evaluation(5.0)
    targets = iter((tmp_path / "first-out.png", tmp_path / "second-out.png"))
    built = []
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda default, _parent=None: built.append(default) or _StubSaveDialog(next(targets)))
    monkeypatch.setattr(window_module, "save_composite",
                        lambda _composite, path, _fmt, _options, _text, _display_transform="srgb", **_kwargs:
                        Path(path))
    window.save()
    window.open_with_path(_png(tmp_path / "second.png"))
    assert window.wait_for_evaluation(5.0)
    window.save()
    assert len(built) == 2
    assert window._last_saved == tmp_path / "second-out.png"


def test_the_save_dialog_builds_and_exposes_its_choices(compositor, tmp_path):
    window, _settings = compositor
    dialog = window_module.CompositorSaveDialog(str(tmp_path / "out.exr"), window)
    try:
        assert dialog.path() == tmp_path / "out.exr"
        assert dialog.format_box.currentData() == "exr"
        assert dialog.depth.currentData() == 32                 # a new EXR save defaults to full float
        dialog.quality.setValue(80)
        options = dialog.options()
        assert options.quality == 80 and options.depth == int(dialog.depth.currentData())
    finally:
        dialog.deleteLater()


# --- the save writer: scene-linear EXR, display-referred LDR ------------------------------------------------------
def test_save_composite_exr_writes_scene_linear_hdr_with_recipe(tmp_path):
    image = np.full((2, 2, 4), (2.5, 0.25, 0.1, 0.5), dtype=np.float32)
    recipe_text = "Fractalchemy compositor recipe\n- Exposure: gain=1.5\n"
    fmt = format_for_path("x.exr")
    options = SaveOptions(depth=32, transparent=True)
    for name, transform in (("default.exr", None), ("explicit.exr", "srgb")):
        path = tmp_path / name
        if transform is None:
            save_dialog_module.save_composite(image, path, fmt, options, recipe_text)   # 5 positional args still work
        else:
            save_dialog_module.save_composite(image, path, fmt, options, recipe_text, transform)
        planes = read_exr_planes(path)
        np.testing.assert_allclose(planes["R"], 1.25, rtol=1e-6, atol=1e-6)             # 2.5 premultiplied by 0.5
        np.testing.assert_allclose(planes["G"], 0.125, rtol=1e-6, atol=1e-6)
        np.testing.assert_allclose(planes["B"], 0.05, rtol=1e-6, atol=1e-6)
        np.testing.assert_allclose(planes["A"], 0.5, rtol=1e-6, atol=1e-6)              # values > 1 survive
        attrs = read_exr_attributes(path)
        assert attrs["fractalchemy:colorspace"] == "linear Rec.709 / sRGB primaries; scene-linear float values"
        assert attrs["fractalchemy:recipe"] == recipe_text
        assert read_embedded_parameters(path, "compositor") == recipe_text
        loaded = load_image(path)
        assert loaded.linear and loaded.alpha == "associated"
        np.testing.assert_allclose(loaded.pixels[0, 0], [2.5, 0.25, 0.1, 0.5], rtol=1e-6, atol=1e-6)


def test_save_composite_ldr_uses_display_transform_and_matches_old_srgb_path(tmp_path, test_transform):
    from fractalchemy.compositor.colour import srgb_to_linear

    image = np.full((2, 2, 4), (0.5, 0.5, 0.5, 1.0), dtype=np.float32)
    recipe_text = "a recipe"
    png_fmt = output_format("png")
    options = SaveOptions(depth=16, transparent=True)
    path = tmp_path / "out.png"
    save_dialog_module.save_composite(image, path, png_fmt, options, recipe_text, "srgb")
    raw = read_png16(path)
    np.testing.assert_allclose(raw[..., :3], 48192, atol=1)                             # sRGB of linear 0.5
    assert np.all(raw[..., 3] == 65535)
    assert read_embedded_parameters(path, "compositor") == recipe_text

    legacy = tmp_path / "legacy.png"                                                    # the old display-referred path …
    save_image(old_to_display_uint16(image), legacy, png_fmt,
               replace(options, parameters=recipe_text, parameters_key="compositor",
                       attributes={"fractalchemy:recipe": recipe_text}))
    np.testing.assert_array_equal(read_png16(legacy), raw)                             # … bit-for-bit under sRGB

    inverted = tmp_path / "inverted.png"
    save_dialog_module.save_composite(image, inverted, png_fmt, options, recipe_text, test_transform)
    inv = read_png16(inverted)
    np.testing.assert_allclose(inv[..., :3], 32768, atol=1)                            # invert(0.5) = 0.5
    assert np.all(inv[..., 3] == 65535)

    dark = np.full((2, 2, 4), (0.25, 0.25, 0.25, 1.0), dtype=np.float32)
    tiff = tmp_path / "inverted.tif"
    save_dialog_module.save_composite(dark, tiff, output_format("tiff"), options, recipe_text, test_transform)
    assert read_embedded_parameters(tiff, "compositor") == recipe_text
    reloaded = load_image(tiff)                                                         # display-inverted through the file
    np.testing.assert_allclose(reloaded.pixels[0, 0, :3], float(srgb_to_linear(np.float32(0.75))), atol=2e-3)

    unknown = tmp_path / "unknown.png"
    save_dialog_module.save_composite(image, unknown, png_fmt, options, recipe_text, "missing")
    np.testing.assert_array_equal(read_png16(unknown), raw)                            # unknown id falls back to sRGB


def test_save_composite_ldr_jpeg_rgb_is_display_referred(tmp_path):
    image = np.full((2, 2, 4), (0.5, 0.5, 0.5, 1.0), dtype=np.float32)
    recipe_text = "jpeg recipe"
    path = tmp_path / "out.jpg"
    save_dialog_module.save_composite(image, path, output_format("jpeg"), SaveOptions(quality=95), recipe_text)
    with Image.open(path) as im:
        arr = np.asarray(im.convert("RGB"))
    np.testing.assert_allclose(arr[..., 0], 188, atol=2)                               # sRGB display of 0.5, not 128
    assert read_embedded_parameters(path, "compositor") == recipe_text


def test_compositor_save_dialog_defaults_exr_to_32_and_preserves_explicit_16(compositor, tmp_path):
    window, _settings = compositor
    dialog = window_module.CompositorSaveDialog(str(tmp_path / "out.exr"), window)
    try:
        assert dialog.format_box.currentData() == "exr"
        assert dialog.depth.currentData() == 32
        assert dialog.options().depth == 32
        dialog.depth.setCurrentIndex(dialog.depth.findData(16))
        assert dialog.options().depth == 16
        dialog.format_box.setCurrentIndex(dialog.format_box.findData("png"))
        dialog.format_box.setCurrentIndex(dialog.format_box.findData("exr"))
        assert dialog.depth.currentData() == 16 and dialog.options().depth == 16       # the explicit choice survives
    finally:
        dialog.deleteLater()
    fresh = window_module.CompositorSaveDialog(str(tmp_path / "again.exr"), window)
    try:
        assert fresh.options().depth == 32                                              # a new dialog defaults to 32
    finally:
        fresh.deleteLater()


def test_renderer_output_panel_exr_default_stays_16(qapp, tmp_path):
    panel = OutputPanel()
    try:
        panel.set_path(str(tmp_path / "out.exr"))
        assert panel.depth.currentData() == 16                                          # the renderer dialog is unchanged
        panel.depth.setCurrentIndex(panel.depth.findData(32))
        assert panel.read(FinalRenderSettings()).depth == 32
        panel.format_box.setCurrentIndex(panel.format_box.findData("png"))
        panel.format_box.setCurrentIndex(panel.format_box.findData("exr"))
        assert panel.depth.currentData() == 16                                          # its existing clamping is unchanged
    finally:
        panel.deleteLater()


def test_window_saves_hdr_exr_with_recipe_and_selected_depth(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png8(tmp_path / "source.png", (255, 255, 255, 128)))
    graph = window.document.graph
    node = window.document.add_node("exposure", 200, 320, {"gain": 2.0})
    window.document.connect(graph.input_node().id, node.id)
    window.document.connect(node.id, graph.viewer_node().id)
    assert window.wait_for_evaluation(5.0)

    target = tmp_path / "hdr.exr"
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda _default, _parent=None: _StubSaveDialog(target, SaveOptions(depth=32, transparent=True)))
    window.save_as()
    assert target.exists()
    planes = read_exr_planes(target)
    alpha = 128 / 255
    np.testing.assert_allclose(planes["R"], 2.0 * alpha, rtol=1e-3, atol=1e-6)          # > 1 survives the write
    np.testing.assert_allclose(planes["A"], alpha, rtol=1e-3, atol=1e-6)
    embedded = read_embedded_parameters(target, "compositor")
    assert "Exposure" in embedded and "gain=2" in embedded
    attrs = read_exr_attributes(target)
    assert attrs["fractalchemy:colorspace"] == "linear Rec.709 / sRGB primaries; scene-linear float values"
    assert window.statusBar().currentMessage().startswith("Saved")

    half = tmp_path / "half.exr"
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda _default, _parent=None: _StubSaveDialog(half, SaveOptions(depth=16, transparent=True)))
    window.save_as()
    assert half.exists() and read_embedded_parameters(half, "compositor") is not None
    pytest.importorskip("OpenEXR")
    import OpenEXR
    channels = OpenEXR.File(str(half), separate_channels=True).channels()
    assert channels["R"].pixels.dtype == np.float16                                     # the explicit 16 → half floats


def test_window_saves_ldr_png_display_referred_with_recipe(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert window.wait_for_evaluation(5.0)
    target = tmp_path / "out.png"
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda _default, _parent=None: _StubSaveDialog(target, SaveOptions(depth=16, transparent=True)))
    window.save_as()
    raw = read_png16(target)
    np.testing.assert_allclose(raw[..., :3], 32896, atol=1)                            # sRGB round-trip of the source
    assert np.all(raw[..., 3] == 65535)
    embedded = read_embedded_parameters(target, "compositor")
    assert embedded is not None and "Fractalchemy compositor recipe" in embedded


def test_window_write_forwards_sixth_display_transform_argument(compositor, test_transform, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png8(tmp_path / "source.png", (64, 64, 64, 255)))
    assert window.wait_for_evaluation(5.0)
    window.set_display_transform(test_transform)
    assert window.display_transform == test_transform

    calls = []

    def _capture(*args, **kwargs):
        calls.append((args, kwargs))
        return args[1]

    monkeypatch.setattr(window_module, "save_composite", _capture)
    window._write(tmp_path / "captured.png", format_for_path("captured.png"), SaveOptions(depth=16))
    args, _kwargs = calls[-1]
    assert len(args) == 6
    raw, path, _fmt, _options, _recipe_text, transform = args
    assert Path(path) == tmp_path / "captured.png"
    assert raw is window.composite and raw.dtype == np.float32                         # the raw linear composite
    np.testing.assert_allclose(raw[..., 0], window.image.pixels[0, 0, 0], atol=1e-7)
    assert transform == test_transform

    target = tmp_path / "inverted.png"
    monkeypatch.setattr(window_module, "save_composite", save_dialog_module.save_composite)
    window._write(target, format_for_path("inverted.png"), SaveOptions(depth=16))
    expected = to_display_uint16(window.composite, test_transform)
    np.testing.assert_array_equal(read_png16(target)[..., :3], expected[..., :3])      # RGB; the PNG is opaque


def test_window_save_errors_surface_warning_without_marking_saved(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    assert window.wait_for_evaluation(5.0)
    target = tmp_path / "out.png"
    monkeypatch.setattr(window_module, "CompositorSaveDialog",
                        lambda _default, _parent=None: _StubSaveDialog(target))
    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    for exc in (OSError("disk full"), ValueError("cannot encode")):
        def _boom(*_args, **_kwargs):
            raise exc
        monkeypatch.setattr(window_module, "save_composite", _boom)
        window.save_as()
    assert len(warnings) == 2
    assert all("Could not save the composite" in call[2] for call in warnings)
    assert any("disk full" in call[2] for call in warnings) and any("cannot encode" in call[2] for call in warnings)
    assert not window.statusBar().currentMessage().startswith("Saved")
    assert window._last_saved is None


def test_facts_panel_save_wording_is_honest(compositor, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png(tmp_path / "source.png"))
    assert window.wait_for_evaluation(5.0)
    html = window.panel.composite_facts.text()
    assert "saved as display-referred 16-bit" not in html
    assert "scene-linear" in html and ("EXR" in html or "OpenEXR" in html)
    assert "display" in html and "sRGB" in html


# --- the persisted display-transform setting --------------------------------------------------------------------------
def test_window_defaults_to_srgb_with_empty_settings(compositor):
    window, _settings = compositor
    assert window.display_transform == "srgb"
    assert window.panel is not None and window.canvas is not None


def test_window_loads_persisted_display_transform_and_reapplies_preview_without_reevaluation(qapp, tmp_path,
                                                                                              test_transform, monkeypatch):
    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    save_display_transform(settings, test_transform)
    window = CompositorWindow(settings=settings)
    window.show()
    qapp.processEvents()
    try:
        assert window.display_transform == test_transform
        source = _png8(tmp_path / "source.png", (128, 128, 128, 255))
        window.open_with_path(source)
        assert window.wait_for_evaluation(5.0)
        raw = window.composite
        active = window.active_viewer()
        np.testing.assert_array_equal(_qimage_rgba(window.canvas.viewer_image(active.id)),
                                      to_display_rgba8(raw, test_transform))

        evaluations = []

        def _no_evaluation(*_args, **_kwargs):
            evaluations.append(True)
            raise AssertionError("the graph must not re-evaluate")

        monkeypatch.setattr(window_module, "evaluate_job", _no_evaluation, raising=False)
        window.set_display_transform("srgb")
        qapp.processEvents()
        assert not evaluations                                                  # previews were re-converted only
        np.testing.assert_array_equal(_qimage_rgba(window.canvas.viewer_image(active.id)),
                                      to_display_rgba8(raw, "srgb"))
        np.testing.assert_array_equal(window.composite, raw)                   # still the raw linear composite

        saved = []
        monkeypatch.setattr(window_module, "save_composite",
                            lambda *args, **_kwargs: saved.append(args) or tmp_path / "captured.png")
        window._write(tmp_path / "out.png", format_for_path("out.png"), SaveOptions(depth=16))
        assert saved[-1][5] == "srgb"
        np.testing.assert_array_equal(saved[-1][0], raw)

        window.save_state()
        settings.sync()
        fresh = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
        assert load_display_transform(fresh) == "srgb"
        monkeypatch.undo()                                                   # the reopened window below evaluates for real
    finally:
        window.close()

    reopened = CompositorWindow(settings=settings)
    try:
        assert reopened.display_transform == "srgb"
        reopened.open_with_path(source)
        assert reopened.wait_for_evaluation(5.0)
        raw2 = reopened.composite
        np.testing.assert_array_equal(_qimage_rgba(reopened.canvas.viewer_image(reopened.active_viewer().id)),
                                      to_display_rgba8(raw2, "srgb"))
    finally:
        reopened.close()


def test_window_can_set_display_transform_and_persists_on_save_state(compositor, test_transform, tmp_path):
    window, settings = compositor
    window.set_display_transform(test_transform)
    assert window.display_transform == test_transform
    window.save_state()
    settings.sync()
    fresh = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    assert load_display_transform(fresh) == test_transform

    window.set_display_transform("bogus")
    assert window.display_transform == "srgb"                                  # unknown ids fall back …
    window.save_state()
    settings.sync()
    again = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    assert load_display_transform(again) == "srgb"                             # … and the fallback persists


def test_window_malformed_persisted_transform_falls_back_silently(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    settings.setValue(DISPLAY_TRANSFORM_KEY, "corrupt-id")
    settings.sync()
    window = CompositorWindow(settings=settings)
    window.show()
    try:
        assert window.display_transform == "srgb"
        window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
        assert window.wait_for_evaluation(5.0)
        target = tmp_path / "out.png"
        save_dialog_module.save_composite(window.composite, target, format_for_path("out.png"),
                                          SaveOptions(depth=16), "recipe")
        np.testing.assert_allclose(read_png16(target)[..., :3], 32896, atol=1)  # plain sRGB output
    finally:
        window.close()


def test_display_setting_does_not_disturb_graph_geometry_persistence(qapp, tmp_path, test_transform):
    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255))
    first = CompositorWindow(settings=settings)
    first.open_with_path(source)
    node = first.canvas.add_node("exposure")
    first.set_display_transform(test_transform)
    first.save_state()
    settings.sync()
    first.close()

    second = CompositorWindow(settings=settings)
    try:
        second.open_with_path(source)
        assert node.id in second.document.graph.nodes                          # the graph survived …
        assert second.display_transform == test_transform                      # … and the transform came back
    finally:
        second.close()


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
    assert window.wait_for_evaluation(5.0)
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


def test_colour_editor_round_trips_display_hex(compositor):
    window, _settings = compositor
    node = window.document.add_node("color", 240, 360)
    window.canvas.select(node.id)
    line = window.properties._editors["color"].findChild(QLineEdit)
    assert line.text() == "#808080"
    assert window.document.graph.nodes[node.id].params["color"] == "#808080"

    line.setText("#ff000080")
    line.editingFinished.emit()
    params = window.document.graph.nodes[node.id].params
    assert params["color"] == "#ff000080"
    output = node_module.process_node("color", {}, params, node_module.EvalContext(1, 1))["output"].array
    np.testing.assert_allclose(output[0, 0, :3], [1.0, 0.0, 0.0], atol=1e-6)
    assert output[0, 0, 3] == pytest.approx(0x80 / 255.0, abs=1e-6)
    assert line.text() == "#ff000080"

    window.document.undo()
    assert window.document.graph.nodes[node.id].params["color"] == "#808080"
    assert line.text() == "#808080"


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
    assert window.wait_for_evaluation(5.0)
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
    assert window.wait_for_evaluation(5.0)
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


# --- WP3-6: evaluator, viewers, facts and save honour actual output dimensions ---------------------------------
def test_window_canvas_facts_status_and_save_use_composite_dimensions(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    input_node = graph.input_node()
    resize = window.document.add_node("resize", 220, 100, {"width": 16, "height": 6, "filter": "Bilinear"})
    window.document.connect(input_node.id, resize.id, "output", "input")
    window.document.connect(resize.id, graph.viewer_node().id, "output", "input")
    assert window.wait_for_evaluation(5.0)

    assert window.composite is not None and window.composite.shape == (6, 16, 4)
    active = window.active_viewer()
    preview = window.canvas.viewer_image(active.id)
    assert preview is not None and not preview.isNull()
    assert (preview.width(), preview.height()) == (16, 6)
    facts = window.panel.composite_facts.text()
    assert re.search(r"16\s*[×x]\s*6", facts)
    assert re.search(r"12\s*[×x]\s*8", facts) is None
    status = window.statusBar().currentMessage()
    assert re.search(r"16\s*[×x]\s*6", status)

    for name in ("resized.png", "resized.exr"):
        target = tmp_path / name
        monkeypatch.setattr(window_module, "CompositorSaveDialog",
                            lambda _default, _parent=None, t=target:
                            _StubSaveDialog(t, SaveOptions(depth=16)))
        window.save_as()
        assert target.exists() and target.stat().st_size > 0
    assert read_png16(tmp_path / "resized.png").shape[:2] == (6, 16)
    planes = read_exr_planes(tmp_path / "resized.exr")
    assert planes and all(plane.shape == (6, 16) for plane in planes.values())


def test_multiple_viewers_facts_and_canvas_report_each_active_viewer_dimensions(compositor, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png8(tmp_path / "source.png", (90, 120, 150, 255), size=(12, 8)))
    graph = window.document.graph
    input_node = graph.input_node()
    direct = graph.viewer_node()
    resize = window.document.add_node("resize", 220, 100, {"width": 6, "height": 4, "filter": "Bilinear"})
    resized = window.document.add_node("viewer", 520, 260)
    window.document.connect(input_node.id, resize.id, "output", "input")
    window.document.connect(resize.id, resized.id, "output", "input")
    assert window.wait_for_evaluation(5.0)

    assert window._composites[direct.id].shape == (8, 12, 4)
    assert window._composites[resized.id].shape == (4, 6, 4)
    window.canvas.select(direct.id)
    facts_direct = window.panel.composite_facts.text()
    assert re.search(r"12\s*[×x]\s*8", facts_direct)
    direct_preview = window.canvas.viewer_image(direct.id)
    assert (direct_preview.width(), direct_preview.height()) == (12, 8)

    window.canvas.select(resized.id)
    facts_resized = window.panel.composite_facts.text()
    assert re.search(r"6\s*[×x]\s*4", facts_resized)
    assert re.search(r"12\s*[×x]\s*8", facts_resized) is None
    assert "2 viewers" in facts_resized
    resized_preview = window.canvas.viewer_image(resized.id)
    assert (resized_preview.width(), resized_preview.height()) == (6, 4)


def test_save_uses_active_viewer_composite_not_other_viewer(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    window.open_with_path(_png8(tmp_path / "source.png", (70, 140, 210, 255), size=(12, 8)))
    graph = window.document.graph
    input_node = graph.input_node()
    primary = graph.viewer_node()
    resize = window.document.add_node("resize", 220, 100, {"width": 6, "height": 4, "filter": "Bilinear"})
    other = window.document.add_node("viewer", 520, 260)
    window.document.connect(input_node.id, resize.id, "output", "input")
    window.document.connect(resize.id, other.id, "output", "input")
    assert window.wait_for_evaluation(5.0)
    assert window._composites[primary.id].shape == (8, 12, 4)
    assert window._composites[other.id].shape == (4, 6, 4)

    real_save = window_module.save_composite
    composites: list[np.ndarray] = []

    def recording_save(composite, path, fmt, options, text, display_transform="srgb", **kwargs):
        composites.append(composite)
        return real_save(composite, path, fmt, options, text, display_transform, **kwargs)

    monkeypatch.setattr(window_module, "save_composite", recording_save)
    window.canvas.select(primary.id)
    assert window.composite is window._composites[primary.id]
    first = tmp_path / "primary.png"
    window._write(first, format_for_path(first), SaveOptions(depth=16))
    assert composites[-1] is window._composites[primary.id]
    assert read_png16(first).shape[:2] == (8, 12)

    window.canvas.select(other.id)
    assert window.composite is window._composites[other.id]
    second = tmp_path / "other.png"
    window._write(second, format_for_path(second), SaveOptions(depth=16))
    assert composites[-1] is window._composites[other.id]
    assert read_png16(second).shape[:2] == (4, 6)


def test_canvas_thumbnail_handles_extreme_aspect_and_empty_safely(compositor):
    window, _settings = compositor
    wide = np.zeros((1, 1000, 4), dtype=np.uint8)
    wide[..., :3] = (255, 0, 0)
    tall = np.zeros((1000, 1, 4), dtype=np.uint8)
    tall[..., :3] = (0, 255, 0)
    wide_image = rgba_to_qimage(wide)
    tall_image = rgba_to_qimage(tall)
    assert not wide_image.isNull() and (wide_image.width(), wide_image.height()) == (1000, 1)
    assert not tall_image.isNull() and (tall_image.width(), tall_image.height()) == (1, 1000)

    base = np.zeros((4, 10, 4), dtype=np.uint8)
    base[..., 3] = 255
    non_contiguous = base[:, ::2, :]
    assert not non_contiguous.flags["C_CONTIGUOUS"]
    sliced = rgba_to_qimage(non_contiguous)
    assert not sliced.isNull() and (sliced.width(), sliced.height()) == (5, 4)

    empty = rgba_to_qimage(np.zeros((0, 0, 4), dtype=np.uint8))
    assert empty.isNull()

    viewer = window.document.graph.viewer_node()
    for image in (wide_image, tall_image, empty):
        window.canvas.set_viewer_image(image, viewer.id)
        grabbed = window.canvas.grab()
        assert grabbed is not None and not grabbed.isNull()


def test_window_shows_diagnostic_and_keeps_unaffected_viewer_previewable(compositor, qapp, monkeypatch, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    input_node = graph.input_node()
    failing_viewer = graph.viewer_node()
    failing = window.document.add_node("exposure", 220, 100, {"gain": 1.5})
    healthy_viewer = window.document.add_node("viewer", 520, 260)
    window.document.connect(input_node.id, failing.id, "output", "input")
    window.document.connect(failing.id, failing_viewer.id, "output", "input")
    window.document.connect(input_node.id, healthy_viewer.id, "output", "input")
    disconnected = window.document.add_node("gamma", 220, 420)      # validation problem, not evaluated

    def boom(_inputs, _params, _context):
        raise RuntimeError("diagnostic boom")

    monkeypatch.setitem(node_module._PROCESSORS, "exposure", boom)
    assert window.wait_for_evaluation(5.0)

    status = window.statusBar().currentMessage()
    facts = window.panel.diagnostics.text()
    for text in (status, facts):
        assert "Exposure" in text and failing.id in text and "diagnostic boom" in text
    assert not window.panel.diagnostics_group.isHidden()
    assert window.panel.diagnostics_group.title() == "Diagnostics"

    # The unrelated viewer still has its exact source pixels.
    preview = window.canvas.viewer_image(healthy_viewer.id)
    assert preview is not None and not preview.isNull()
    expected = rgba_to_qimage(to_display_rgba8(window.image.pixels, window.display_transform))
    np.testing.assert_array_equal(_qimage_rgba(preview), _qimage_rgba(expected))

    # Validation problems remain a separate labelled group/content.
    assert not window.panel.problems_group.isHidden()
    assert window.panel.problems_group.title() == "Validation"
    assert "Gamma" in window.panel.problems.text()
    assert "Gamma" not in window.panel.diagnostics.text()

    # Selecting the failing node surfaces its diagnostic in Properties; a healthy node clears it.
    window.canvas.select(failing.id)
    assert "diagnostic boom" in window.properties.diagnostic_label.text()
    assert "diagnostic boom" in window.properties.diagnostics_text()
    assert failing.id in window.properties.diagnostic_label.text()
    window.canvas.select(healthy_viewer.id)
    assert window.properties.diagnostic_label.text() == ""
    assert window.properties.diagnostics_text() == ""

    # Evaluation never blocks the event loop: a queued callback still fires.
    fired: list[bool] = []
    QTimer.singleShot(0, lambda: fired.append(True))
    qapp.processEvents()
    assert fired == [True]
    assert disconnected.id in graph.nodes


def test_window_shows_read_image_error_in_facts_and_properties_and_browse_keeps_absolute(compositor, qapp,
                                                                                          monkeypatch, tmp_path):
    window, _settings = compositor
    ref = tmp_path / "ref"
    ref.mkdir()
    source = _png8(ref / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id, "output", "input")
    assert window.wait_for_evaluation(5.0)

    # The unresolved relative path appears in the Diagnostics group and the status bar, with the
    # resolved path; the stored parameter stays relative until the user browses.
    facts = window.panel.diagnostics.text()
    status = window.statusBar().currentMessage()
    resolved = str((ref / "missing.png").resolve())
    for text in (facts, status):
        assert "missing.png" in text and "Read Image" in text and read.id in text
        assert resolved in text
    assert not window.panel.diagnostics_group.isHidden()
    assert graph.nodes[read.id].params["path"] == "missing.png"

    # Selecting the failing node surfaces its diagnostic in Properties.
    window.canvas.select(read.id)
    assert "missing.png" in window.properties.diagnostics_text()
    assert "missing.png" in window.properties.diagnostic_label.text()

    # Browse stores the absolute chosen file; evaluation then succeeds and every diagnostic clears.
    picked = _png8(tmp_path / "picked.png", (200, 40, 40, 255), size=(6, 4))
    monkeypatch.setattr(window_module, "QFileDialog",
                        SimpleNamespace(getOpenFileName=lambda *_args, **_kwargs: (str(picked), "")))
    window._browse_read_image(read.id, "path")
    assert graph.nodes[read.id].params["path"] == str(picked)
    assert window.wait_for_evaluation(5.0)
    assert window.diagnostics == []
    assert window.panel.diagnostics_group.isHidden()
    assert window.properties.diagnostics_text() == ""
    assert window.composite is not None


# --- WP4-3: diagnostics through the evaluator and window UI ---------------------------------------------------------
def test_window_displays_validation_and_diagnostics_as_separate_groups(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id, "output", "input")
    disconnected = window.document.add_node("gamma", 220, 420)      # a validation problem only
    assert window.wait_for_evaluation(5.0)

    assert not window.panel.problems_group.isHidden()
    assert not window.panel.diagnostics_group.isHidden()
    assert window.panel.problems_group.title() == "Validation"
    assert window.panel.diagnostics_group.title() == "Diagnostics"
    problems = window.panel.problems.text()
    diagnostics = window.panel.diagnostics.text()
    assert "Gamma" in problems and "Gamma" not in diagnostics
    assert "missing.png" in diagnostics and "not found" in diagnostics
    assert "missing.png" not in problems

    # Fix the Read Image path and remove the disconnected node: both groups clear.
    fixed = _png8(tmp_path / "fixed.png", (10, 200, 30, 255), size=(6, 4))
    window.document.set_param(read.id, "path", str(fixed))
    window.document.remove_node(disconnected.id)
    assert window.wait_for_evaluation(5.0)
    assert window.diagnostics == []
    assert window.panel.diagnostics_group.isHidden()
    assert window.panel.problems_group.isHidden()
    assert window.composite is not None


def test_window_status_concise_and_properties_show_selected_node_diagnostic(compositor, qapp, monkeypatch,
                                                                             tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id, "output", "input")
    assert window.wait_for_evaluation(5.0)

    status = window.statusBar().currentMessage()
    assert status.startswith("1 diagnostic")
    facts = window.panel.diagnostics.text()
    assert "Read Image" in facts and "missing.png" in facts
    window.canvas.select(read.id)
    assert "missing.png" in window.properties.diagnostics_text()
    window.canvas.select(graph.input_node().id)
    assert window.properties.diagnostics_text() == ""

    # A second failing node makes the status plural; facts list both, properties only the selected one.
    def explode(_inputs, _params, _context):
        raise RuntimeError("boom processor")

    monkeypatch.setitem(node_module._PROCESSORS, "exposure", explode)
    boom = window.document.add_node("exposure", 220, 300)
    boom_viewer = window.document.add_node("viewer", 520, 300)
    window.document.connect(graph.input_node().id, boom.id, "output", "input")
    window.document.connect(boom.id, boom_viewer.id, "output", "input")
    healthy = window.document.add_node("viewer", 520, 460)
    window.document.connect(graph.input_node().id, healthy.id, "output", "input")
    assert window.wait_for_evaluation(5.0)

    assert window.statusBar().currentMessage().startswith("2 diagnostics")
    facts = window.panel.diagnostics.text()
    assert "Read Image" in facts and "Exposure" in facts and "boom processor" in facts
    window.canvas.select(boom.id)
    assert "boom processor" in window.properties.diagnostics_text()
    assert "missing.png" not in window.properties.diagnostics_text()
    window.canvas.select(healthy.id)
    assert window.properties.diagnostics_text() == ""


def test_window_theme_recolour_preserves_diagnostics_and_validation(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id, "output", "input")
    window.document.add_node("gamma", 220, 420)
    assert window.wait_for_evaluation(5.0)
    facts = window.panel.diagnostics.text()
    problems = window.panel.problems.text()
    assert facts and problems
    manager = theme_manager()
    try:
        manager.apply("Nord", persist=False)
        window.canvas.repaint()
        # The recolour re-renders the HTML (theme colours) but the diagnostic and validation text survives.
        recoloured = window.panel.diagnostics.text()
        recoloured_problems = window.panel.problems.text()
        assert re.sub(r"<[^>]+>", "", recoloured) == re.sub(r"<[^>]+>", "", facts)
        assert re.sub(r"<[^>]+>", "", recoloured_problems) == re.sub(r"<[^>]+>", "", problems)
        assert "missing.png" in recoloured and "Gamma" in recoloured_problems
        assert not window.panel.diagnostics_group.isHidden()
        assert not window.panel.problems_group.isHidden()
    finally:
        manager.apply(catalog.SYSTEM, persist=False)


def test_unaffected_viewer_preview_remains_after_failure(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    failing_viewer = graph.viewer_node()
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, failing_viewer.id, "output", "input")
    invert = window.document.add_node("invert", 220, 340)
    healthy_viewer = window.document.add_node("viewer", 520, 340)
    window.document.connect(graph.input_node().id, invert.id, "output", "input")
    window.document.connect(invert.id, healthy_viewer.id, "output", "input")
    assert window.wait_for_evaluation(5.0)

    # The healthy viewer still shows the exact invert output.
    preview = window.canvas.viewer_image(healthy_viewer.id)
    assert preview is not None and not preview.isNull()
    inverted = window.image.pixels.copy()
    inverted[..., :3] = 1.0 - inverted[..., :3]
    expected = rgba_to_qimage(to_display_rgba8(inverted, window.display_transform))
    np.testing.assert_array_equal(_qimage_rgba(preview), _qimage_rgba(expected))

    # The failing viewer is a transparent default — not a blanked-out window — and the failure is reported.
    failing = window.canvas.viewer_image(failing_viewer.id)
    assert failing is not None and not failing.isNull()
    assert _qimage_rgba(failing)[..., 3].max() == 0
    assert "missing.png" in window.statusBar().currentMessage()
    assert "missing.png" in window.panel.diagnostics.text()


def test_clean_evaluation_clears_previous_diagnostics(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id, "output", "input")
    assert window.wait_for_evaluation(5.0)
    assert window.diagnostics and not window.panel.diagnostics_group.isHidden()

    fixed = _png8(tmp_path / "fixed.png", (10, 200, 30, 255), size=(6, 4))
    window.document.set_param(read.id, "path", str(fixed))
    window.canvas.select(read.id)
    assert window.wait_for_evaluation(5.0)

    assert window.diagnostics == []
    assert window.panel.diagnostics.text() == "" and window.panel.diagnostics_group.isHidden()
    assert "diagnostic" not in window.statusBar().currentMessage().lower()
    assert window.properties.diagnostics_text() == ""
    assert window.properties.diagnostic_label.text() == ""
    assert window.composite is not None


def test_properties_panel_exposes_diagnostics_api_compatibly(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    disconnected = window.document.add_node("gamma", 220, 420)
    assert window.wait_for_evaluation(5.0)
    assert window.panel.problems_group.title() == "Validation"
    assert "Gamma" in window.panel.problems.text()

    record = EvaluationDiagnostic(severity="warning", node_id=disconnected.id, kind="domain",
                                  title="Gamma", message="a sample warning")
    window.panel.set_diagnostics([record])
    assert window.panel.diagnostics_group.title() == "Diagnostics"
    assert "a sample warning" in window.panel.diagnostics.text()
    assert "Gamma" in window.panel.problems.text()                    # set_problems is unchanged

    window.panel.set_diagnostics([])
    assert window.panel.diagnostics.text() == "" and window.panel.diagnostics_group.isHidden()
    assert "Gamma" in window.panel.problems.text()                    # validation is untouched

    window._show_facts()                                              # the window keeps both groups in sync
    assert "Gamma" in window.panel.problems.text()
    assert window.panel.diagnostics.text() == ""


# --- WP4-5: the current-frame control ----------------------------------------------------------------------------
def test_window_has_frame_control_default_zero(compositor, qapp):
    window, _settings = compositor
    assert window._frame == 0 and window.frame == 0
    spin = window.frame_spin
    assert isinstance(spin, QSpinBox)
    assert spin.value() == 0 and spin.toolTip() == "Evaluation frame"
    assert spin.minimum() == 0 and spin.maximum() == 100000 and spin.singleStep() == 1
    # No source is loaded: the control exists and setting a value is safe (the evaluation finds nothing to do).
    window.set_frame(5)
    assert window.frame == 5 and spin.value() == 5
    window.evaluate_sync()
    assert window.composite is None


def test_frame_change_passes_frame_to_evaluation_and_updates_time_output(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 6))
    window.open_with_path(source)
    graph = window.document.graph
    time_node = window.document.add_node("time", 120, 60)
    ramp = window.document.add_node("color_ramp", 300, 60)
    window.document.connect(time_node.id, ramp.id)
    window.document.connect(ramp.id, graph.viewer_node().id)          # replaces the plain input passthrough
    window.evaluate_sync()
    assert window.composite is not None and window.composite[..., 0].max() == 0.0    # frame 0 -> black

    real_runner = window._job_runner
    frames: list[int] = []

    def spy(job_graph, job_image, **kwargs):
        frames.append(kwargs["frame"])
        return real_runner(job_graph, job_image, **kwargs)

    window._job_runner = spy

    window.set_frame(3)
    assert window.wait_for_evaluation(5.0)
    assert frames == [3] and window.frame == 3

    window.frame_spin.setValue(4)                                     # the control schedules the same job
    assert window.wait_for_evaluation(5.0)
    assert frames == [3, 4] and window.frame == 4

    # The window's composite equals the standalone evaluation at the same frames (white for n >= 1).
    standalone = CompositorGraph()
    t = standalone.add_node("time", 0, 0)
    r = standalone.add_node("color_ramp", 100, 0)
    v = standalone.add_node("viewer", 200, 0)
    standalone.connect(t.id, r.id)
    standalone.connect(r.id, v.id)
    for frame in (0, 3, 4):
        expected = evaluate(standalone, window.image.pixels, frame=frame)
        assert expected is not None
        if frame >= 1:
            assert expected[..., 0].min() == 1.0 and expected[..., 3].min() == 1.0    # white
        else:
            assert expected[..., 0].max() == 0.0 and expected[..., 3].min() == 1.0    # black
    np.testing.assert_allclose(window.composite, evaluate(standalone, window.image.pixels, frame=4), atol=1e-5)


def test_frame_change_preserves_graph_and_undo_history(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 200, 200)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    assert window.document.can_undo is True
    before = window.document.graph.to_dict()

    window.set_frame(5)
    assert window.wait_for_evaluation(5.0)

    # The frame change records no undo step and leaves the graph exactly as it was.
    assert window.document.can_undo is True and window.document.can_redo is False
    assert window.document.graph.to_dict() == before
    window.document.undo()
    assert window.document.graph.to_dict() != before                  # undo still reverts the earlier edit
    assert window.frame == 5 and window.frame_spin.value() == 5


def test_open_new_source_resets_frame_same_path_refresh_preserves(compositor, qapp, tmp_path):
    window, _settings = compositor
    source_a = _png8(tmp_path / "a.png", (10, 20, 30, 255), size=(8, 6))
    source_b = _png8(tmp_path / "b.png", (200, 100, 50, 255), size=(10, 8))
    window.open_with_path(source_a)
    graph = window.document.graph
    time_node = window.document.add_node("time", 120, 60)
    ramp = window.document.add_node("color_ramp", 300, 60)
    window.document.connect(time_node.id, ramp.id)
    window.document.connect(ramp.id, graph.viewer_node().id)
    window.set_frame(5)
    assert window.wait_for_evaluation(5.0)
    assert window.composite is not None and window.composite[..., 0].min() == 1.0     # frame 5 -> white

    window.open_with_path(source_b)                 # a different source resets the frame before evaluating
    assert window.wait_for_evaluation(5.0)
    assert window.frame == 0 and window.frame_spin.value() == 0
    assert window.composite is not None and window.composite[..., 0].max() == 0.0     # evaluated at frame 0

    window.set_frame(5)
    assert window.wait_for_evaluation(5.0)
    window.refresh()                                # a same-path refresh keeps the current frame
    assert window.wait_for_evaluation(5.0)
    assert window.frame == 5 and window.frame_spin.value() == 5
    assert window.composite[..., 0].min() == 1.0
    window.open_with_path(source_b)                 # re-opening the same path also keeps it
    assert window.wait_for_evaluation(5.0)
    assert window.frame == 5 and window.frame_spin.value() == 5


def test_frame_control_no_source_and_close_clean(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "frame_control.ini"), QSettings.Format.IniFormat)
    window = CompositorWindow(settings=settings)
    window.show()
    qapp.processEvents()
    try:
        window.set_frame(7)                         # no source: scheduling and evaluating are safe
        assert window.wait_for_evaluation(5.0)
        assert window.frame == 7 and window.composite is None
        window.frame_spin.setValue(2)
        assert window.wait_for_evaluation(5.0)
        assert window.frame == 2
    finally:
        window.close()
    assert not window._timer.isActive()             # closing leaves no pending evaluation behind


def test_frame_is_session_only_and_not_persisted(compositor, qapp, tmp_path):
    window, settings = compositor
    source = _png8(tmp_path / "source.png", (64, 64, 64, 255), size=(8, 6))
    window.open_with_path(source)
    window.set_frame(5)
    assert window.wait_for_evaluation(5.0)
    window.save_state()
    settings.sync()
    assert not [key for key in settings.allKeys() if "frame" in key.lower()]

    reopened = CompositorWindow(settings=settings)
    try:
        assert reopened._frame == 0 and reopened.frame_spin.value() == 0
    finally:
        reopened.close()


# --- WP4-7: facts, properties and honest save wording ------------------------------------------------------------------
def _plain_html(html: str) -> str:
    """HTML with its tags stripped, for content assertions that survive theme recolouring."""
    return re.sub(r"<[^>]+>", "", html)


def test_facts_panel_reports_source_path_error_actual_composite_frame_and_separate_groups(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    resize = window.document.add_node("resize", 220, 100, {"width": 16, "height": 12})
    window.document.connect(graph.input_node().id, resize.id)
    window.document.connect(resize.id, graph.viewer_node().id)
    window.evaluate_sync()

    source_facts = window.panel.source_facts.text()
    composite = window.panel.composite_facts.text()
    assert str(source) in source_facts                                   # the facts name the source path
    assert "16 × 12" in _plain_html(composite)                           # the resize's actual dims, not the source's
    assert "showing <b>Output</b>" in composite                          # the active viewer is always named
    assert "Frame 0" in _plain_html(composite)
    assert "scene-linear" in composite and "OpenEXR" in composite        # honest save wording
    assert "saved as display-referred 16-bit" not in composite.lower()

    window.set_frame(5)
    assert window.wait_for_evaluation(5.0)
    assert "Frame 5" in _plain_html(window.panel.composite_facts.text())

    # A missing source replaces the stale facts with the load error.
    window.open_with_path(tmp_path / "missing.png")
    assert "Source missing or unreadable" in window.panel.source_facts.text()
    assert "Source missing or unreadable" in _plain_html(window.panel.composite_facts.text())
    assert "16 × 12" not in _plain_html(window.panel.composite_facts.text())

    # Back on the good source, with a validation problem and a diagnostic: two labelled groups.
    window.open_with_path(source)
    window.document.add_node("gamma", 220, 420)                          # disconnected: a validation problem
    read = window.document.add_node("read_image", 220, 250, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id)
    window.evaluate_sync()
    assert window.panel.problems_group.title() == "Validation"
    assert window.panel.diagnostics_group.title() == "Diagnostics"
    assert "Gamma" in _plain_html(window.panel.problems.text())
    assert "missing.png" in _plain_html(window.panel.diagnostics.text())
    assert "missing.png" not in _plain_html(window.panel.problems.text())


def test_facts_set_diagnostics_and_properties_diagnostic_display_for_missing_read_image(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id)
    window.evaluate_sync()

    facts = _plain_html(window.panel.diagnostics.text())
    assert "missing.png" in facts and "not found" in facts               # the reason and the (resolved) path
    assert read.id in facts and "Read Image" in facts                    # node id and title
    assert graph.nodes[read.id].params["path"] == "missing.png"          # the stored parameter stays relative

    window.canvas.select(read.id)
    assert read.id in window.properties.diagnostics_text()
    assert "missing.png" in window.properties.diagnostics_text()
    assert "missing.png" in _plain_html(window.properties.diagnostic_label.text())
    assert not window.properties.diagnostic_label.isHidden()

    healthy = window.document.add_node("exposure", 220, 400)             # selecting a healthy node clears the label
    window.document.connect(graph.input_node().id, healthy.id)
    window.document.connect(healthy.id, window.document.add_node("viewer", 520, 400).id)
    window.canvas.select(healthy.id)
    assert window.properties.diagnostics_text() == ""
    assert window.properties.diagnostic_label.text() == "" and window.properties.diagnostic_label.isHidden()


def test_theme_recolour_preserves_facts_diagnostics_and_validation(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    window.document.add_node("gamma", 220, 420)
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    window.document.connect(read.id, graph.viewer_node().id)
    window.evaluate_sync()
    diagnostics = _plain_html(window.panel.diagnostics.text())
    problems = _plain_html(window.panel.problems.text())
    assert diagnostics and problems

    manager = theme_manager()
    try:
        manager.apply("Nord", persist=False)
        window.canvas.repaint()
        assert _plain_html(window.panel.diagnostics.text()) == diagnostics
        assert _plain_html(window.panel.problems.text()) == problems
        assert not window.panel.diagnostics_group.isHidden()
        assert not window.panel.problems_group.isHidden()
        window._recolour()                                               # the direct recolour path keeps them too
        assert _plain_html(window.panel.diagnostics.text()) == diagnostics
        assert _plain_html(window.panel.problems.text()) == problems
    finally:
        manager.apply(catalog.SYSTEM, persist=False)


def test_undo_redo_and_evaluate_do_not_lose_or_duplicate_diagnostics(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    read = window.document.add_node("read_image", 220, 100, {"path": "missing.png"})
    failing = graph.viewer_node()
    window.document.connect(read.id, failing.id)
    invert = window.document.add_node("invert", 220, 400)
    healthy = window.document.add_node("viewer", 520, 400)
    window.document.connect(graph.input_node().id, invert.id)
    window.document.connect(invert.id, healthy.id)
    window.evaluate_sync()
    assert len(window.diagnostics) == 1 and window.diagnostics[0].node_id == read.id

    window.document.add_node("exposure", 400, 100)                       # an edit, an undo and a redo ...
    assert window.wait_for_evaluation(5.0)
    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    window.document.redo()
    assert window.wait_for_evaluation(5.0)

    assert len(window.diagnostics) == 1 and window.diagnostics[0].node_id == read.id    # still exactly one
    facts = window.panel.diagnostics.text()
    assert facts.count(read.id) == 1                                     # no duplicate rows
    assert "not found" in _plain_html(facts)

    window.document.remove_node(read.id)                                 # removing the node clears its diagnostic
    assert window.wait_for_evaluation(5.0)
    assert window.diagnostics == []
    assert window.panel.diagnostics.text() == "" and window.panel.diagnostics_group.isHidden()
    assert window.properties.diagnostics_text() == ""                   # ... and nothing stale in Properties
    preview = window.canvas.viewer_image(healthy.id)                    # the healthy branch stays previewed
    assert preview is not None and not preview.isNull()


def test_multi_viewer_active_label_and_dims_in_facts(compositor, qapp, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    first = graph.viewer_node()
    first.title_override = "A view"
    resize_a = window.document.add_node("resize", 220, 60, {"width": 16, "height": 12})
    window.document.connect(graph.input_node().id, resize_a.id)
    window.document.connect(resize_a.id, first.id)
    second = window.document.add_node("viewer", 220, 400)
    second.title_override = "B view"
    resize_b = window.document.add_node("resize", 400, 400, {"width": 8, "height": 6})
    window.document.connect(graph.input_node().id, resize_b.id)
    window.document.connect(resize_b.id, second.id)
    window.evaluate_sync()

    calls = []
    real_runner = window._job_runner

    def spy(job_graph, job_image, **kwargs):
        calls.append(1)
        return real_runner(job_graph, job_image, **kwargs)

    window._job_runner = spy

    window.canvas.select(second.id)                                      # switching viewers updates facts ...
    assert "B view" in _plain_html(window.panel.composite_facts.text())
    assert "8 × 6" in _plain_html(window.panel.composite_facts.text())
    assert "Composite 8 × 6" in window.statusBar().currentMessage()
    assert window.composite is not None and window.composite.shape[:2] == (6, 8)

    window.canvas.select(first.id)                                       # ... and the status names the active dims
    assert "A view" in _plain_html(window.panel.composite_facts.text())
    assert "16 × 12" in _plain_html(window.panel.composite_facts.text())
    assert "Composite 16 × 12" in window.statusBar().currentMessage()
    assert window.composite is not None and window.composite.shape[:2] == (12, 16)
    assert calls == []                                                   # without an evaluation call


# --- WP5-6: active viewer selection and raw-composite save integration ------------------------------------------
def test_active_viewer_selection_updates_composite_without_reevaluation(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (64, 128, 192, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    viewer_a = graph.viewer_node()
    viewer_a.title_override = "A view"
    viewer_b = window.document.add_node("viewer", 520, 260)
    viewer_b.title_override = "B view"
    resize = window.document.add_node("resize", 220, 100, {"width": 6, "height": 4, "filter": "Bilinear"})
    window.document.connect(graph.input_node().id, resize.id, "output", "input")
    window.document.connect(resize.id, viewer_b.id, "output", "input")
    assert window.evaluate_sync()
    assert window._composites[viewer_a.id].shape == (8, 12, 4)
    assert window._composites[viewer_b.id].shape == (4, 6, 4)

    calls: list[int] = []
    real_runner = window._job_runner

    def spy(job_graph, job_image, **kwargs):
        calls.append(1)
        return real_runner(job_graph, job_image, **kwargs)

    window._job_runner = spy
    saved: list[np.ndarray] = []

    def capture_save(composite, *_args, **_kwargs):
        saved.append(composite)
        return None

    monkeypatch.setattr(window_module, "save_composite", capture_save)

    window.canvas.select(viewer_b.id)
    assert window._active_viewer_id == viewer_b.id
    assert window.composite is window._composites[viewer_b.id]
    assert not calls and not window._timer.isActive()
    np.testing.assert_array_equal(_qimage_rgba(window.canvas.viewer_image(viewer_b.id)),
                                  to_display_rgba8(window._composites[viewer_b.id], window.display_transform))
    facts_b = _plain_html(window.panel.composite_facts.text())
    assert "B view" in facts_b and "6 × 4" in facts_b and "12 × 8" not in facts_b
    assert "Composite 6 × 4" in window.statusBar().currentMessage()
    window._write(tmp_path / "b.png", format_for_path("b.png"), SaveOptions(depth=16))
    assert saved and saved[-1] is window._composites[viewer_b.id]

    window.canvas.select(viewer_a.id)
    assert window._active_viewer_id == viewer_a.id
    assert window.composite is window._composites[viewer_a.id]
    assert not calls and not window._timer.isActive()
    np.testing.assert_array_equal(_qimage_rgba(window.canvas.viewer_image(viewer_a.id)),
                                  to_display_rgba8(window._composites[viewer_a.id], window.display_transform))
    facts_a = _plain_html(window.panel.composite_facts.text())
    assert "A view" in facts_a and "12 × 8" in facts_a and "6 × 4" not in facts_a
    assert "Composite 12 × 8" in window.statusBar().currentMessage()
    window._write(tmp_path / "a.png", format_for_path("a.png"), SaveOptions(depth=16))
    assert saved and saved[-1] is window._composites[viewer_a.id]


def test_cache_cleanup_releases_ownership_and_save_uses_raw_composite(compositor, monkeypatch, tmp_path):
    window, _settings = compositor
    source = _png8(tmp_path / "source.png", (70, 140, 210, 255), size=(12, 8))
    window.open_with_path(source)
    graph = window.document.graph
    resize = window.document.add_node("resize", 220, 100, {"width": 6, "height": 4, "filter": "Bilinear"})
    window.document.connect(graph.input_node().id, resize.id, "output", "input")
    window.document.connect(resize.id, graph.viewer_node().id, "output", "input")
    assert window.evaluate_sync()
    cache_obj = window.cache
    assert cache_obj is not None and cache_obj.stats().entries > 0
    stats_before = cache_obj.stats()
    raw = window.composite
    assert raw is not None and raw.shape == (4, 6, 4)
    assert raw.shape[:2] != window.image.pixels.shape[:2]
    raw_before = raw.copy()

    saved: list[np.ndarray] = []

    def capture_save(composite, *_args, **_kwargs):
        saved.append(composite)
        return None

    monkeypatch.setattr(window_module, "save_composite", capture_save)
    window._write(tmp_path / "out.png", format_for_path("out.png"), SaveOptions(depth=16))
    assert saved and saved[-1] is raw
    assert saved[-1].shape == (4, 6, 4)
    assert cache_obj.stats() == stats_before
    np.testing.assert_array_equal(raw, raw_before)

    window._cleanup_evaluation()
    assert window.cache is None
    assert not window._timer.isActive()
    assert window._worker_pool.activeThreadCount() == 0
    window._cleanup_evaluation()
    assert window.cache is None
    window.close()
    assert window.cache is None



# --- WP6-3: .fcomp.json graph export/import --------------------------------------------------------------------------
def _wire_exposure_graph(gain: float = 2.0) -> CompositorGraph:
    graph = CompositorGraph.default()
    graph.title = "Imported 東京"
    node = graph.add_node("exposure", 180.0, 42.5, {"gain": gain})
    graph.connect(graph.input_node().id, node.id)
    graph.connect(node.id, graph.viewer_node().id)
    assert graph.validate() == []
    return graph


def test_window_import_replaces_graph_one_undo_step_persists_and_refreshes(compositor_window, monkeypatch, tmp_path):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    window.document.add_node("gamma", 100.0, 100.0)               # pre-import edit history
    assert window.wait_for_evaluation(5.0)
    before_graph = window.document.graph.to_dict()
    pre_composite = window.composite.copy()
    assert pre_composite is not None and window.document.can_undo

    imported = _wire_exposure_graph(2.0)
    path = tmp_path / "incoming.fcomp.json"
    io_module.export_graph(path, imported)
    filters = []

    def fake_open(_parent, _caption, _start, filter_text, *_args, **_kwargs):
        filters.append(filter_text)
        return (str(path), "")

    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", fake_open)
    before_undo_steps = len(window.document._undo)
    window.import_graph_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert filters == [window_module.GRAPH_FILTER] == ["Compositor graph (*.fcomp.json)"]
    assert window.document.graph.to_dict() == imported.to_dict()
    assert window.document.can_undo and len(window.document._undo) == before_undo_steps + 1
    assert not window.document.can_redo
    assert load_graph(settings, source).to_dict() == imported.to_dict()
    assert window.composite is not None
    np.testing.assert_allclose(window.composite[..., 0], pre_composite[..., 0] * 2.0, rtol=1e-4, atol=1e-4)
    assert not window.canvas._viewer_image.isNull()
    assert window.diagnostics == []
    assert window.statusBar().currentMessage().startswith("Imported")

    # undo restores the pre-import graph and keeps older history reachable; redo reapplies the import
    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == before_graph
    assert window.document.can_undo and window.document.can_redo
    window.document.redo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == imported.to_dict()
    assert not window.document.can_redo


@pytest.mark.parametrize("case", ["malformed", "wrong-version", "invalid-graph", "io-error", "cancel"])
def test_window_import_error_leaves_graph_history_selection_and_settings_untouched(compositor_window, monkeypatch,
                                                                                   tmp_path, case):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    node = window.document.add_node("exposure", 100.0, 100.0, {"gain": 1.25})
    window.document.set_param(node.id, "gain", 1.5)
    window.canvas.select(node.id)
    assert window.wait_for_evaluation(5.0)

    before = {
        "graph": window.document.graph.to_dict(),
        "undo": [dict(step) for step in window.document._undo],
        "redo": [dict(step) for step in window.document._redo],
        "selection": window.canvas.selected,
        "saved": load_graph(settings, source).to_dict(),
        "generation": window._evaluation_generation,
        "status": window.statusBar().currentMessage(),
    }
    jobs = []
    real_runner = window._job_runner

    def spy(*args, **kwargs):
        jobs.append(1)
        return real_runner(*args, **kwargs)

    window._job_runner = spy
    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    bad = tmp_path / "bad.fcomp.json"
    expected = ""
    if case == "malformed":
        bad.write_text("{not json", encoding="utf-8")
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                            lambda *_a, **_k: (str(bad), window_module.GRAPH_FILTER))
        expected = "json"
    elif case == "wrong-version":
        payload = {"format": io_module.GRAPH_FORMAT, "version": 2,
                   "graph": CompositorGraph.default().to_dict()}
        bad.write_text(json.dumps(payload), encoding="utf-8")
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                            lambda *_a, **_k: (str(bad), window_module.GRAPH_FILTER))
        expected = "version"
    elif case == "invalid-graph":
        viewer_only = CompositorGraph()
        viewer_only.add_node("viewer", 0.0, 0.0)
        payload = {"format": io_module.GRAPH_FORMAT, "version": io_module.GRAPH_FORMAT_VERSION,
                   "graph": viewer_only.to_dict()}
        bad.write_text(json.dumps(payload), encoding="utf-8")
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                            lambda *_a, **_k: (str(bad), window_module.GRAPH_FILTER))
        expected = "validation"
    elif case == "io-error":
        monkeypatch.setattr(window_module, "import_graph",
                            lambda _path: (_ for _ in ()).throw(OSError("disk full")))
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                            lambda *_a, **_k: (str(tmp_path / "missing.fcomp.json"), window_module.GRAPH_FILTER))
        expected = "disk full"
    else:
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", lambda *_a, **_k: ("", ""))

    window.import_graph_action.trigger()
    assert window.document.graph.to_dict() == before["graph"]
    assert [dict(step) for step in window.document._undo] == before["undo"]
    assert [dict(step) for step in window.document._redo] == before["redo"]
    assert window.canvas.selected == before["selection"]
    assert load_graph(settings, source).to_dict() == before["saved"]
    assert window._evaluation_generation == before["generation"]
    assert not window._timer.isActive()
    assert jobs == []
    if case == "cancel":
        assert warnings == [] and window.statusBar().currentMessage() == before["status"]
    else:
        assert len(warnings) == 1
        message = warnings[0][2]
        assert "could not import" in message.lower() and expected in message.lower(), message


def test_window_export_writes_current_graph_extension_and_handles_errors(compositor_window, monkeypatch, tmp_path):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (96, 192, 64, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    node = window.document.add_node("exposure", 140.0, 80.0, {"gain": 1.75})
    window.canvas.select(node.id)
    assert window.wait_for_evaluation(5.0)
    expected_graph = window.document.graph.to_dict()
    settings.sync()
    before_settings = {key: settings.value(key) for key in settings.allKeys()}

    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    filters = []

    def fake_save(_parent, _caption, _start, filter_text, *_args, **_kwargs):
        filters.append(filter_text)
        return (str(tmp_path / "mygraph"), "")

    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", fake_save)
    window.export_graph_action.trigger()
    target = tmp_path / "mygraph.fcomp.json"
    assert target.exists()
    assert filters == [window_module.GRAPH_FILTER] == ["Compositor graph (*.fcomp.json)"]
    data = json.loads(target.read_text(encoding="utf-8"))
    assert set(data) == {"format", "version", "graph"}
    assert data["format"] == io_module.GRAPH_FORMAT and data["version"] == io_module.GRAPH_FORMAT_VERSION
    assert data["graph"] == expected_graph
    assert window.statusBar().currentMessage().startswith("Exported")
    settings.sync()
    assert {key: settings.value(key) for key in settings.allKeys()} == before_settings

    # an existing exact suffix is not doubled
    exact = tmp_path / "named.fcomp.json"
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(exact), ""))
    window.export_graph_action.trigger()
    assert exact.exists() and not Path(f"{exact}.fcomp.json").exists()

    # cancel: silent, no file
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", lambda *_a, **_k: ("", ""))
    window.export_graph_action.trigger()
    assert not (tmp_path / "cancel.fcomp.json").exists() and warnings == []

    # error: one warning, error status, graph/selection unchanged, no file
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName",
                        lambda *_a, **_k: (str(tmp_path / "failed"), ""))
    monkeypatch.setattr(window_module, "export_graph",
                        lambda *_a, **_k: (_ for _ in ()).throw(OSError("disk full")))
    window.export_graph_action.trigger()
    assert len(warnings) == 1 and "disk full" in warnings[0][2]
    assert "fail" in window.statusBar().currentMessage().lower()
    assert not (tmp_path / "failed.fcomp.json").exists()
    assert window.document.graph.to_dict() == expected_graph and window.canvas.selected == node.id


def test_fcomp_constants_extensions_and_presets_unchanged(compositor_window, monkeypatch, tmp_path):
    window, settings = compositor_window
    assert io_module.GRAPH_FORMAT == "fractalchemy-compositor-graph"
    assert io_module.GRAPH_FORMAT_VERSION == 3
    assert "GRAPH_FORMAT" in io_module.__all__ and "GRAPH_FORMAT_VERSION" in io_module.__all__
    assert window_module.GRAPH_FILTER == "Compositor graph (*.fcomp.json)"

    source = _png8(tmp_path / "source.png", (80, 80, 80, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    monkeypatch.setattr(window_module.QInputDialog, "getText", lambda *_a, **_k: ("Keep me", True))
    window._save_preset()
    presets_before = {name: graph.to_dict() for name, graph in load_presets(settings).items()}
    assert list(presets_before) == ["Keep me"]

    exported_base = tmp_path / "exported"
    saved_filters = []

    def fake_save(_parent, _caption, _start, filter_text, *_args, **_kwargs):
        saved_filters.append(filter_text)
        return (str(exported_base), "")

    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", fake_save)
    window.export_graph_action.trigger()
    exported = tmp_path / "exported.fcomp.json"
    assert exported.exists() and saved_filters == [window_module.GRAPH_FILTER]
    assert {name: graph.to_dict() for name, graph in load_presets(settings).items()} == presets_before

    # export appends only when absent; an existing .fcomp.json name is used as given
    suffix_given = tmp_path / "given.fcomp.json"
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(suffix_given), ""))
    window.export_graph_action.trigger()
    assert suffix_given.exists() and not Path(f"{suffix_given}.fcomp.json").exists()

    # modify the graph, then import the exported graph through the UI with the exact filter
    window.document.add_node("gamma", 220.0, 120.0)
    assert window.wait_for_evaluation(5.0)
    opened_filters = []

    def fake_open(_parent, _caption, _start, filter_text, *_args, **_kwargs):
        opened_filters.append(filter_text)
        return (str(exported), "")

    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", fake_open)
    window.import_graph_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert opened_filters == [window_module.GRAPH_FILTER]
    assert window.document.graph.to_dict() == io_module.import_graph(exported).to_dict()
    assert load_graph(settings, source).to_dict() == window.document.graph.to_dict()
    assert {name: graph.to_dict() for name, graph in load_presets(settings).items()} == presets_before
    assert "exported.fcomp.json" not in load_presets(settings)


# --- WP6-6: apply-effect and import-effect UI actions ------------------------------------------------------------
def _job_spy(window):
    """Count evaluation jobs submitted through the window's runner."""
    jobs = []
    real_runner = window._job_runner

    def spy(*args, **kwargs):
        jobs.append(1)
        return real_runner(*args, **kwargs)

    window._job_runner = spy
    return jobs


def _settings_snapshot(settings):
    settings.sync()
    return {key: settings.value(key) for key in settings.allKeys()}


def _state_snapshot(window, settings, jobs):
    settings.sync()
    return {
        "graph": window.document.graph.to_dict(),
        "undo": [dict(step) for step in window.document._undo],
        "redo": [dict(step) for step in window.document._redo],
        "counter": window.document.graph._counter,
        "selection": window.canvas.selected,
        "link": window.canvas.selected_link,
        "settings": {key: settings.value(key) for key in settings.allKeys()},
        "generation": window._evaluation_generation,
        "jobs": len(jobs),
    }


def _effects_submenu(menu):
    matches = [action.menu() for action in menu.actions()
               if action.menu() is not None and action.text() == "Effects"]
    assert len(matches) == 1
    return matches[0]


def _builtin_actions(menu):
    actions = [action for action in menu.actions() if not action.isSeparator()]
    builtins = list(builtin_effects())
    assert [action.text() for action in actions] == [f.title for f in builtins] + ["Import Effect…"]
    assert [action.data() for action in actions[:-1]] == [f.name for f in builtins]
    return actions


def _bw_cyclic_fragment():
    """An otherwise well-formed fragment whose two merge nodes form a cycle."""
    return EffectFragment(
        name="Cyclic", title="Cyclic",
        nodes=[
            GraphNode("__input__", "__effect_input__", 0.0, 0.0, {}, "Input", False),
            GraphNode("a", "merge", 100.0, 0.0, default_params("merge"), "", False),
            GraphNode("b", "merge", 220.0, 0.0, default_params("merge"), "", False),
            GraphNode("__output__", "__effect_output__", 340.0, 0.0, {}, "Output", False),
        ],
        links=[
            Link("__input__", "a", "output", "a"),
            Link("a", "b", "output", "a"),
            Link("b", "a", "output", "b"),
            Link("b", "__output__", "output", "input"),
        ],
    )


def test_selected_link_accessor_select_link_and_context_menu_effect_actions(compositor_window, monkeypatch):
    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 140.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    link = next(link for link in graph.links if link.source == exposure.id)
    assert canvas.selected is None and canvas.selected_link is None

    events = []
    canvas.selection_changed.connect(events.append)
    assert canvas.select_link(link) is True
    assert canvas.selected_link == link and canvas.selected is None
    assert events == [None]
    assert canvas.select_link(link) is True and events == [None]       # already selected: no duplicate signal

    selectable = cells.node_rect(graph.nodes[exposure.id])
    mouse_press(canvas, canvas.world_to_screen(selectable.center()))
    mouse_release(canvas, canvas.world_to_screen(selectable.center()))
    assert canvas.selected == exposure.id and canvas.selected_link is None
    assert events[-1] == exposure.id
    events.clear()
    assert canvas.select_link(link) is True and events == [None]
    assert canvas.select_link(Link("missing-1", "missing-2")) is False
    assert canvas.selected_link == link and events == [None]

    builtins = list(builtin_effects())
    assert [action.text() for action in window.effects_menu.actions() if not action.isSeparator()] == \
        [f.title for f in builtins] + ["Import Effect…"]
    menu_actions = _builtin_actions(window.effects_menu)
    assert window.import_effect_action is menu_actions[-1]
    assert window.effects_menu.actions()[len(builtins)].isSeparator()
    assert all(action.isEnabled() for action in menu_actions)

    menus = []
    real_menu = canvas_module.QMenu

    class CapturingMenu(real_menu):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            menus.append(self)

        def exec(self, *args, **kwargs):
            return None

    monkeypatch.setattr(canvas_module, "QMenu", CapturingMenu)
    canvas._context_menu(canvas.world_to_screen(_wire_midpoint(graph, link)))
    link_menu = menus[-1]
    assert "Delete link" in [action.text() for action in link_menu.actions()]
    effects = _effects_submenu(link_menu)
    context_actions = _builtin_actions(effects)
    assert all(action.isEnabled() for action in context_actions)
    assert any(action.isSeparator() for action in effects.actions())
    assert not any("save selection" in action.text().lower()
                   for action in link_menu.actions() + effects.actions())

    canvas._context_menu(canvas.world_to_screen(selectable.center()))
    node_menu = menus[-1]
    node_texts = [action.text() for action in node_menu.actions()]
    assert {"Collapse Node", "Duplicate", "Delete"}.issubset(node_texts)
    node_effects = _effects_submenu(node_menu)
    node_actions = _builtin_actions(node_effects)
    assert all(not action.isEnabled() for action in node_actions)
    # WP7-8 replaced the old "no save-selection action" assertion: the node menu now carries it,
    # enabled because the right-click selected the node.
    save_actions = [action for action in node_menu.actions() if action.text() == "Save Selection as Effect…"]
    assert len(save_actions) == 1 and save_actions[0].isEnabled()
    assert not any("save selection" in action.text().lower() for action in node_effects.actions())

    # With a node selected (no wire), the window actions are disabled and triggering them is a no-op.
    canvas.select(exposure.id)
    assert all(not action.isEnabled() for action in menu_actions)
    before = (graph.to_dict(), len(window.document._undo), len(window.document._redo),
              window._evaluation_generation)
    dialogs = []
    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                        lambda *args, **kwargs: dialogs.append(args) or ("", ""))
    for action in menu_actions:
        action.trigger()
    assert dialogs == []
    assert (graph.to_dict(), len(window.document._undo), len(window.document._redo),
            window._evaluation_generation) == before

    # Clicking a wire selects it and enables the actions.
    monkeypatch.setattr(canvas_module, "QMenu", real_menu)
    mouse_press(canvas, canvas.world_to_screen(_wire_midpoint(graph, link)))
    mouse_release(canvas, canvas.world_to_screen(_wire_midpoint(graph, link)))
    assert canvas.selected_link == link
    assert all(action.isEnabled() for action in menu_actions)

    # Disabled context-menu actions do not emit or release a built-in on a no-wire click.
    menus.clear()
    monkeypatch.setattr(canvas_module, "QMenu", CapturingMenu)
    canvas.select(exposure.id)
    emitted = []
    canvas.effect_requested.connect(emitted.append)
    canvas.import_effect_requested.connect(lambda: emitted.append("import"))
    canvas._context_menu(canvas.world_to_screen(selectable.center()))
    for action in _builtin_actions(_effects_submenu(menus[-1])):
        assert not action.isEnabled()
        action.trigger()
    assert emitted == []


def test_apply_builtin_effect_to_selected_wire_one_undo_persist_selects_and_evaluates(compositor_window, tmp_path):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (192, 64, 32, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    link = graph.links[0]
    before_graph = graph.to_dict()
    before_nodes = set(graph.nodes)
    before_composite = window.composite.copy()
    assert window.canvas.select_link(link) is True

    actions = _builtin_actions(window.effects_menu)
    action = next(item for item in actions if item.data() == "Black & White")
    assert action.isEnabled()
    undo_before = len(window.document._undo)
    action.trigger()
    assert window.wait_for_evaluation(5.0)

    inserted = [node_id for node_id in graph.nodes if node_id not in before_nodes]
    fragment = next(f for f in builtin_effects() if f.name == "Black & White")
    real_nodes = [node for node in fragment.nodes if node.kind not in ("__effect_input__", "__effect_output__")]
    assert [graph.nodes[node_id].kind for node_id in inserted] == [node.kind for node in real_nodes]
    assert link not in graph.links and graph.validate() == []
    assert window.canvas.selected == inserted[-1]
    assert window.canvas.selected_link is None
    assert len(window.document._undo) == undo_before + 1 and not window.document.can_redo
    assert window.statusBar().currentMessage().startswith("Applied")
    assert load_graph(settings, source).to_dict() == graph.to_dict()
    assert window.composite is not None and not window.canvas._viewer_image.isNull()
    assert not np.allclose(window.composite, before_composite)
    np.testing.assert_allclose(window.composite[..., 0], window.composite[..., 1], atol=1e-4)
    np.testing.assert_allclose(window.composite[..., 1], window.composite[..., 2], atol=1e-4)
    after_graph = graph.to_dict()

    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == before_graph
    window.document.redo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == after_graph
    assert load_graph(settings, source).to_dict() == after_graph


def test_apply_imported_effect_valid_and_invalid_cancel(compositor_window, monkeypatch, tmp_path):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (160, 100, 50, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    jobs = _job_spy(window)
    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    opened = {"path": "", "filter": None}

    def fake_open(_parent, _caption, _start, filter_text, *_args, **_kwargs):
        opened["filter"] = filter_text
        return (opened["path"], "")

    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", fake_open)
    graph = window.document.graph
    baseline_link = graph.links[0]
    assert window.canvas.select_link(baseline_link) is True
    valid_file = tmp_path / "imported.fxe.json"
    fragment_data = builtin_effects()[0].to_dict()
    fragment_data["name"] = "Imported Test"
    fragment_data["title"] = "Imported Test"

    # Cancel: silent, no state change or evaluation.
    baseline = _state_snapshot(window, settings, jobs)
    status = window.statusBar().currentMessage()
    opened["path"] = ""
    window.import_effect_action.trigger()
    assert opened["filter"] == window_module.EFFECT_FILTER == "Effect files (*.fxe.json)"
    assert warnings == [] and jobs == [] and window.statusBar().currentMessage() == status
    assert _state_snapshot(window, settings, jobs) == baseline

    # Malformed JSON: one warning, state untouched, original link still selected.
    bad = tmp_path / "malformed.fxe.json"
    bad.write_text("{not json", encoding="utf-8")
    opened["path"] = str(bad)
    warnings.clear()
    window.import_effect_action.trigger()
    assert len(warnings) == 1 and "json" in warnings[0][2].lower()
    assert "json" in window.statusBar().currentMessage().lower()
    assert _state_snapshot(window, settings, jobs) == baseline
    assert window.canvas.selected_link == baseline_link
    assert window.canvas.selected is None and jobs == []

    # Successful retry on the same path after the error.
    valid_file.write_text(json.dumps(fragment_data), encoding="utf-8")
    opened["path"] = str(valid_file)
    warnings.clear()
    graph = window.document.graph
    before_nodes = set(graph.nodes)
    undo_before = len(window.document._undo)
    window.import_effect_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert warnings == []
    inserted = [node_id for node_id in graph.nodes if node_id not in before_nodes]
    assert inserted and window.canvas.selected == inserted[-1]
    assert graph.validate() == []
    assert baseline_link not in graph.links
    assert len(window.document._undo) == undo_before + 1
    assert not window.canvas._viewer_image.isNull()
    assert window.statusBar().currentMessage().startswith("Applied")
    assert load_graph(settings, source).to_dict() == graph.to_dict()

    # Undo back to the baseline, re-select its wire, and test unknown-kind and non-image failures.
    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == baseline["graph"]
    baseline_link = window.document.graph.links[0]
    assert window.canvas.select_link(baseline_link) is True
    jobs.clear()

    unknown = tmp_path / "unknown.fxe.json"
    unknown_data = dict(fragment_data)
    unknown_data["nodes"] = [dict(node) for node in fragment_data["nodes"]]
    unknown_data["nodes"][1]["kind"] = "definitely_unknown"
    unknown.write_text(json.dumps(unknown_data), encoding="utf-8")
    before = _state_snapshot(window, settings, jobs)
    opened["path"] = str(unknown)
    warnings.clear()
    window.import_effect_action.trigger()
    assert len(warnings) == 1 and "unknown" in warnings[0][2].lower()
    assert _state_snapshot(window, settings, jobs) == before
    assert window.canvas.selected_link == baseline_link and jobs == []

    scalar_graph = CompositorGraph()
    time_node = scalar_graph.add_node("time", 0.0, 0.0)
    math_node = scalar_graph.add_node("math", 200.0, 0.0)
    scalar_graph.connect(time_node.id, math_node.id, "output", "input")
    scalar_link = scalar_graph.links[0]
    window.document.replace_graph(scalar_graph)
    assert window.wait_for_evaluation(5.0)
    assert window.canvas.select_link(scalar_link) is True
    jobs.clear()
    before = _state_snapshot(window, settings, jobs)
    opened["path"] = str(valid_file)
    warnings.clear()
    undo_before = len(window.document._undo)
    window.import_effect_action.trigger()
    assert len(warnings) == 1 and "image link" in warnings[0][2].lower()
    assert "image link" in window.statusBar().currentMessage().lower()
    assert _state_snapshot(window, settings, jobs) == before
    assert window.canvas.selected_link == scalar_link and len(window.document._undo) == undo_before
    assert jobs == []


def test_apply_effect_without_wire_and_disabled_actions_noop(compositor_window, monkeypatch, tmp_path):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (140, 90, 40, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    jobs = _job_spy(window)
    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    dialog_calls = []
    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                        lambda *args, **kwargs: dialog_calls.append(args) or ("", ""))
    fragment = builtin_effects()[0]
    actions = _builtin_actions(window.effects_menu)
    assert window.import_effect_action is actions[-1]
    assert all(not action.isEnabled() for action in actions)

    baseline = _state_snapshot(window, settings, jobs)
    assert window.apply_effect_fragment(fragment) is None
    assert window.statusBar().currentMessage() == "Select a wire to apply an effect"
    assert _state_snapshot(window, settings, jobs) == baseline
    assert warnings == [] and jobs == []

    for action in actions:
        action.trigger()
    assert dialog_calls == [] and warnings == [] and jobs == []
    assert _state_snapshot(window, settings, jobs)["graph"] == baseline["graph"]
    assert _state_snapshot(window, settings, jobs)["undo"] == baseline["undo"]
    assert _state_snapshot(window, settings, jobs)["redo"] == baseline["redo"]

    window.canvas.select(window.document.graph.viewer_node().id)
    assert all(not action.isEnabled() for action in actions)
    baseline = _state_snapshot(window, settings, jobs)
    assert window.apply_effect_fragment(fragment) is None
    assert window.statusBar().currentMessage() == "Select a wire to apply an effect"
    for action in actions:
        action.trigger()
    assert dialog_calls == [] and _state_snapshot(window, settings, jobs) == baseline

    # Input -> Viewer is protected but still a valid apply target.
    graph = window.document.graph
    link = graph.links[0]
    before_nodes = set(graph.nodes)
    assert window.canvas.select_link(link) is True
    assert all(action.isEnabled() for action in actions)
    undo_before = len(window.document._undo)
    builtin_action = next(action for action in actions if action.data() == fragment.name)
    builtin_action.trigger()
    assert window.wait_for_evaluation(5.0)
    inserted = [node_id for node_id in graph.nodes if node_id not in before_nodes]
    assert graph.validate() == [] and link not in graph.links and inserted
    assert window.canvas.selected == inserted[-1] and window.canvas.selected_link is None
    assert len(window.document._undo) == undo_before + 1
    assert window.statusBar().currentMessage().startswith("Applied")
    assert warnings == [] and not window.canvas._viewer_image.isNull()
    assert load_graph(settings, source).to_dict() == graph.to_dict()


@pytest.mark.parametrize("case", ["scalar-link", "cyclic-fragment"])
def test_apply_effect_core_error_before_mutation_reports_status(compositor_window, monkeypatch, tmp_path, case):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 96, 64, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    jobs = _job_spy(window)
    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    if case == "scalar-link":
        scalar_graph = CompositorGraph()
        time_node = scalar_graph.add_node("time", 0.0, 0.0)
        math_node = scalar_graph.add_node("math", 200.0, 0.0)
        scalar_graph.connect(time_node.id, math_node.id, "output", "input")
        scalar_link = scalar_graph.links[0]
        window.document.replace_graph(scalar_graph)
        assert window.wait_for_evaluation(5.0)
        assert window.canvas.select_link(scalar_link) is True
        fragment = builtin_effects()[0]
        expected = "image link"
    else:
        link = window.document.graph.links[0]
        assert window.canvas.select_link(link) is True
        fragment = _bw_cyclic_fragment()
        assert any("cycle" in problem for problem in fragment.validate())
        expected = "cycle"

    jobs.clear()
    before = _state_snapshot(window, settings, jobs)
    assert window.apply_effect_fragment(fragment) is None
    assert len(warnings) == 1 and expected in warnings[0][2].lower()
    assert expected in window.statusBar().currentMessage().lower()
    assert _state_snapshot(window, settings, jobs) == before
    assert jobs == [] and not window._timer.isActive()


# --- WP6-7: recover an embedded graph from a saved image (UI action) ------------------------------------------------
def _image_with_graph(path: Path, graph: CompositorGraph, fmt_key: str = "png") -> Path:
    """Write a small image with `graph`'s JSON embedded in the format's graph metadata (PNG / EXR / SVG)."""
    image = np.zeros((4, 6, 4), dtype=np.uint16)
    image[..., 3] = 65535
    save_image(image, path, output_format(fmt_key),
               SaveOptions(depth=32 if fmt_key == "exr" else 16,
                           graph_json=json.dumps(graph.to_dict(), sort_keys=True, ensure_ascii=True)))
    return path


def _recoverable_graph(gain: float = 2.0) -> CompositorGraph:
    """A wired input→exposure→viewer graph with title, node title and counter set, for recovery round-trips."""
    graph = CompositorGraph.default()
    graph.title = "Recovered 東京"
    node = graph.add_node("exposure", 180.0, 42.5, {"gain": gain})
    node.title_override = "Exposure node"
    graph.connect(graph.input_node().id, node.id)
    graph.connect(node.id, graph.viewer_node().id)
    graph._counter = 25
    assert graph.validate() == []
    return graph


@pytest.mark.parametrize("fmt_key", ["png", "exr", "svg"])
def test_window_recover_recovers_png_exr_svg_as_one_undo_step_and_persists(compositor_window, monkeypatch, tmp_path,
                                                                            fmt_key):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    window.document.add_node("gamma", 100.0, 100.0)                # pre-recovery edit history
    assert window.wait_for_evaluation(5.0)
    before_graph = window.document.graph.to_dict()
    pre_composite = window.composite.copy()
    assert pre_composite is not None and window.document.can_undo

    recovered = _recoverable_graph(2.0)
    embedded = _image_with_graph(tmp_path / f"embedded.{fmt_key}", recovered, fmt_key)
    captions, filters = [], []

    def fake_open(_parent, caption, _start, filter_text, *_args, **_kwargs):
        captions.append(caption)
        filters.append(filter_text)
        return (str(embedded), "")

    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", fake_open)
    before_steps = len(window.document._undo)
    window.recover_graph_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert window.recover_graph_action.text() == "Recover Graph from Image…"
    assert "Recover Graph" in captions[0] and window_module.RECOVER_FILTER in filters
    assert window.document.graph.to_dict() == recovered.to_dict()
    assert window.document.can_undo and len(window.document._undo) == before_steps + 1
    assert not window.document.can_redo
    assert load_graph(settings, source).to_dict() == recovered.to_dict()
    np.testing.assert_allclose(window.composite[..., :3], pre_composite[..., :3] * 2.0, rtol=1e-4, atol=1e-4)
    assert not window.canvas._viewer_image.isNull()
    assert window.diagnostics == []
    assert window.statusBar().currentMessage().startswith("Recovered")

    # undo restores the pre-recovery graph as one step; redo re-recovers
    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == before_graph
    assert window.document.can_undo and window.document.can_redo
    window.document.redo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == recovered.to_dict()
    assert not window.document.can_redo


@pytest.mark.parametrize("case", ["no-metadata", "recipe-only", "malformed", "invalid-graph",
                                  "unsupported", "missing", "cancel"])
def test_recover_errors_and_cancel_leave_graph_history_selection_settings_untouched(compositor_window, monkeypatch,
                                                                                    tmp_path, case):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    node = window.document.add_node("exposure", 100.0, 100.0, {"gain": 1.25})
    window.document.set_param(node.id, "gain", 1.5)
    window.canvas.select(node.id)
    assert window.wait_for_evaluation(5.0)

    image = np.zeros((2, 3, 4), dtype=np.uint16)
    image[..., 3] = 65535
    recipe = "Fractalchemy compositor recipe <flame>\n- Exposure: gain=2\n"
    target = tmp_path / "target.png"
    if case == "no-metadata":
        save_image(image, target, output_format("png"), SaveOptions(depth=16))
    elif case == "recipe-only":
        save_image(image, target, output_format("png"),
                   SaveOptions(depth=16, parameters=recipe, parameters_key="compositor"))
    elif case == "malformed":
        save_image(image, target, output_format("png"), SaveOptions(depth=16, graph_json="{bad json"))
    elif case == "invalid-graph":
        data = _recoverable_graph().to_dict()
        data["links"] = data["links"][:1]                          # parses, but the exposure never feeds the Output
        save_image(image, target, output_format("png"),
                   SaveOptions(depth=16, graph_json=json.dumps(data, sort_keys=True, ensure_ascii=True)))
    elif case == "unsupported":
        target = tmp_path / "target.tiff"
        target.write_bytes(b"not really a tiff")
    elif case == "missing":
        target = tmp_path / "missing.png"
    files_before = sorted(entry.name for entry in tmp_path.iterdir())

    jobs = _job_spy(window)
    before = _state_snapshot(window, settings, jobs)
    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    if case == "cancel":
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", lambda *_a, **_k: ("", ""))
    else:
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(target), ""))
    window.recover_graph_action.trigger()

    if case == "cancel":
        assert warnings == []
    else:
        assert len(warnings) == 1
        reason = warnings[0][2]
        if case in ("no-metadata", "recipe-only"):
            assert "no embedded graph" in reason.lower()
        elif case == "unsupported":
            assert "unsupported" in reason.lower()
        elif case == "missing":
            assert str(target) in reason and "read" in reason.lower()
        else:
            assert "parse" in reason.lower() or "validation" in reason.lower()
    assert _state_snapshot(window, settings, jobs) == before
    assert jobs == [] and not window._timer.isActive()
    assert sorted(entry.name for entry in tmp_path.iterdir()) == files_before


def test_recover_file_filter_supported_formats_and_no_auto_recovery(compositor_window, monkeypatch, tmp_path):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    before_graph = window.document.graph.to_dict()

    # the open dialog offers exactly the three embedded-graph formats and says what it does; cancel is silent
    calls = []

    def fake_open(_parent, caption, _start, filter_text, *_args, **_kwargs):
        calls.append((caption, filter_text))
        return ("", "")

    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", fake_open)
    warnings = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **_kwargs: warnings.append(args))
    window.recover_graph_action.trigger()
    assert len(calls) == 1
    caption, filter_text = calls[0]
    assert "Recover Graph" in caption
    for token in ("*.png", "*.exr", "*.svg"):
        assert token in filter_text
    for banned in ("*.tif", "*.tiff", "*.jpg", "*.jpeg", "*.webp", "*.bmp", "*.avif", "*.heic", "*.jxl",
                   "*.fcomp"):
        assert banned not in filter_text
    assert warnings == []
    assert window.document.graph.to_dict() == before_graph

    # open_with_path never reads embedded graphs or auto-recovers, even on a PNG carrying one
    embedded_graph = _recoverable_graph(3.0)
    embedded = _image_with_graph(tmp_path / "embedded.png", embedded_graph, "png")
    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(embedded), ""))
    window.open_with_path(embedded)
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == before_graph
    assert window.document.graph.to_dict() != embedded_graph.to_dict()
    assert warnings == []

    # the explicit action still works afterwards
    window.recover_graph_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == embedded_graph.to_dict()
    assert warnings == []


def test_recovered_graph_muted_title_counter_roundtrip_evaluates(compositor_window, monkeypatch, tmp_path):
    window, settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 6))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    pre_recovery = window.document.graph.to_dict()

    graph = _recoverable_graph(2.0)
    exposure = next(node for node in graph.nodes.values() if node.kind == "exposure")
    exposure.muted = True                                          # WP5-4: a muted node passes its input through
    embedded = _image_with_graph(tmp_path / "muted.png", graph, "png")
    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(embedded), ""))
    window.recover_graph_action.trigger()
    assert window.wait_for_evaluation(5.0)

    recovered = window.document.graph
    recovered_dict = recovered.to_dict()                           # snapshot: later edits mutate the live graph
    assert recovered.title == "Recovered 東京"
    assert recovered._counter == 25
    node = next(node for node in recovered.nodes.values() if node.kind == "exposure")
    assert node.muted and node.title_override == "Exposure node" and node.params["gain"] == 2.0
    # the muted exposure passes the source through unchanged (WP5-4 semantics)
    np.testing.assert_allclose(window.composite, window.image.pixels, rtol=1e-5, atol=1e-5)

    # adding a node assigns an id whose counter is above the recovered counter, with no duplicate ids
    added = window.document.add_node("gamma", 300.0, 80.0)
    assert window.wait_for_evaluation(5.0)
    assert int(added.id.rsplit("-", 1)[-1]) > 25
    ids = [existing.id for existing in window.document.graph.nodes.values()]
    assert len(ids) == len(set(ids))

    # a second recovery toggles back via undo, and re-recovering works again
    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == recovered_dict
    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == pre_recovery
    window.recover_graph_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == recovered_dict
    window.document.undo()
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == pre_recovery


# --- WP7-6: mute/bypass UI ------------------------------------------------------------------------------------------
def test_mute_shortcut_action_context_one_undo_and_protected_status(compositor_window, monkeypatch):
    """The M key and the Edit action mute the eligible selection as one undo step; protected nodes are named."""
    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 140.0, 320.0)
    blur = window.document.add_node("blur", 420.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, blur.id)
    canvas.update()
    messages: list[str] = []
    canvas.status.connect(messages.append)
    action = window.mute_selected_action

    canvas.set_selection([exposure.id, blur.id])
    assert action.isEnabled() and action.text() == "Mute"          # at least one eligible node is unmuted
    canvas.setFocus()
    stack = len(window.document._undo)
    QTest.keyClick(canvas, Qt.Key.Key_M)
    assert graph.nodes[exposure.id].muted and graph.nodes[blur.id].muted
    assert len(window.document._undo) == stack + 1                 # one undo step for the batch
    assert action.text() == "Unmute"                                # refreshed through the document listener
    QTest.keyClick(canvas, Qt.Key.Key_M)
    assert not graph.nodes[exposure.id].muted and not graph.nodes[blur.id].muted
    assert len(window.document._undo) == stack + 2
    assert action.text() == "Mute"

    canvas.set_selection([graph.input_node().id, exposure.id, graph.viewer_node().id])
    assert action.isEnabled()                                      # the exposure is eligible
    messages.clear()
    QTest.keyClick(canvas, Qt.Key.Key_M)
    assert graph.nodes[exposure.id].muted
    assert any("cannot be muted" in message and "Input" in message and "Output" in message
               for message in messages)                            # the skipped protected nodes are named

    canvas.set_selection([graph.input_node().id, graph.viewer_node().id])
    assert not action.isEnabled()                                  # nothing eligible: disabled
    stack = len(window.document._undo)
    messages.clear()
    QTest.keyClick(canvas, Qt.Key.Key_M)
    action.trigger()
    assert len(window.document._undo) == stack                     # neither the key nor the trigger records
    assert any("cannot be muted" in message for message in messages)

    generator = window.document.add_node("gradient", 700.0, 420.0)  # generators are eligible
    canvas.update()
    canvas.set_selection([generator.id])
    assert action.text() == "Mute"
    QTest.keyClick(canvas, Qt.Key.Key_M)
    assert graph.nodes[generator.id].muted

    menus: list = []                                                # the context menu carries the same action
    real_menu = canvas_module.QMenu

    class CapturingMenu(real_menu):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            menus.append(self)

        def exec(self, *args, **kwargs):
            return None

    monkeypatch.setattr(canvas_module, "QMenu", CapturingMenu)
    rect = cells.node_rect(graph.nodes[exposure.id])
    canvas._context_menu(canvas.world_to_screen(rect.center()))
    texts = [item.text() for item in menus[-1].actions()]
    assert "Unmute" in texts and "Mute" not in texts               # the exposure is muted now
    context_mute = next(item for item in menus[-1].actions() if item.text() in ("Mute", "Unmute"))
    assert context_mute.isEnabled()


def test_mute_context_action_text_mixed_selection_and_enablement(compositor_window, monkeypatch):
    """The action targets `Mute` while any eligible node is unmuted; the batch flips the whole eligible set."""
    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    a = window.document.add_node("exposure", 140.0, 320.0)
    b = window.document.add_node("blur", 420.0, 320.0)
    window.document.connect(graph.input_node().id, a.id)
    window.document.connect(a.id, b.id)
    canvas.update()
    action = window.mute_selected_action

    canvas.set_selection([a.id, b.id])
    window.document.set_muted(a.id, True)                          # A muted, B unmuted
    assert action.isEnabled() and action.text() == "Mute"
    stack = len(window.document._undo)
    action.trigger()
    assert len(window.document._undo) == stack + 1                 # one step for the batch
    assert graph.nodes[b.id].muted and graph.nodes[a.id].muted     # B muted; A already was
    assert action.text() == "Unmute"
    action.trigger()
    assert len(window.document._undo) == stack + 2
    assert not graph.nodes[a.id].muted and not graph.nodes[b.id].muted

    canvas.clear_selection()
    assert not action.isEnabled() and action.text() == "Unmute"    # no selection: disabled
    canvas.set_selection([a.id])
    assert action.isEnabled() and action.text() == "Mute"          # selection changes refresh …
    window.document.set_muted(a.id, True)
    assert action.isEnabled() and action.text() == "Unmute"        # … state changes refresh too
    canvas.set_selection([graph.input_node().id, graph.viewer_node().id])
    assert not action.isEnabled()                                  # protected only: disabled

    canvas.clear_selection()
    menus: list = []
    real_menu = canvas_module.QMenu

    class CapturingMenu(real_menu):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            menus.append(self)

        def exec(self, *args, **kwargs):
            return None

    monkeypatch.setattr(canvas_module, "QMenu", CapturingMenu)
    canvas._context_menu(canvas.world_to_screen(QPointF(1000.0, 700.0)))
    assert not any(item.text() in ("Mute", "Unmute") for item in menus[-1].actions())


def test_window_mute_action_persists_evaluates_bypass_warning_and_undo(compositor_window, tmp_path):
    """Muting evaluates the bypass, persists with the graph, undoes cleanly, and warns for generators."""
    window, _settings = compositor_window
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0, {"gain": 2.5})
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    assert window.wait_for_evaluation(5.0)
    graded = window.composite.copy()
    assert window.image is not None and not np.allclose(graded, window.image.pixels)

    window.canvas.set_selection([exposure.id])
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, Qt.Key.Key_M)
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.nodes[exposure.id].muted
    np.testing.assert_allclose(window.composite, window.image.pixels, atol=1e-6)   # muted → bypass
    assert all(item.kind != "muted" for item in window.diagnostics)                # no warning for a bypass
    assert load_graph(_settings, str(source)).nodes[exposure.id].muted             # persisted with the graph

    window.undo_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert not window.document.graph.nodes[exposure.id].muted
    np.testing.assert_allclose(window.composite, graded, atol=1e-6)                # recomputed, not stale cache

    generator = window.document.add_node("gradient", 480.0, 420.0)                 # a muted generator warns
    second_output = window.document.add_viewer(760.0, 420.0)                        # … but only a reachable one
    window.document.connect(generator.id, second_output.id)                          #   is evaluated
    window.canvas.update()
    window.canvas.set_selection([generator.id])
    window.mute_selected_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert any(item.kind == "muted" and item.node_id == generator.id for item in window.diagnostics)
    assert "muted" in window.panel.diagnostics.text() and window.panel.diagnostics_group.isVisible()


# --- WP7-7: copy/paste UI -------------------------------------------------------------------------------------------
def test_canvas_copy_paste_shortcuts_mime_prefix_focus_and_repeated_offsets(compositor_window, tmp_path):
    """Canvas-only Ctrl+C/V: canonical MIME + prefixed text out, offset pastes in, focus keeps other widgets safe."""
    from PySide6.QtWidgets import QApplication

    from fractalchemy.compositor.clipboard import MIME_TYPE, TEXT_PREFIX, selection_payload, serialize_payload

    window, _settings = compositor_window
    canvas = window.canvas
    source = _png8(tmp_path / "source.png", (128, 128, 128, 255))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0, {"gain": 2.5})
    blur = window.document.add_node("blur", 460.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, blur.id)
    window.document.connect(blur.id, graph.viewer_node().id)
    canvas.update()
    canvas.set_selection([exposure.id, blur.id])
    origin = (exposure.x, exposure.y, blur.x, blur.y)
    messages: list[str] = []
    canvas.status.connect(messages.append)
    clipboard = QApplication.clipboard()
    saved = clipboard.mimeData()
    ctrl = Qt.KeyboardModifier.ControlModifier
    try:
        canvas.setFocus()
        stack = len(window.document._undo)
        QTest.keyClick(canvas, Qt.Key.Key_C, ctrl)                    # Ctrl+C: MIME bytes + prefixed text
        mime = clipboard.mimeData()
        assert mime is not None and mime.hasFormat(MIME_TYPE)
        text = serialize_payload(selection_payload(window.document.graph, [exposure.id, blur.id]))
        assert bytes(mime.data(MIME_TYPE)) == text.encode("utf-8")
        assert mime.text() == TEXT_PREFIX + text
        assert any("Copied 2 nodes" in message for message in messages)

        QTest.keyClick(canvas, Qt.Key.Key_V, ctrl)                    # Ctrl+V: one undo step, pasted + selected
        assert window.wait_for_evaluation(5.0)
        fresh = canvas.selected_ids()
        assert len(fresh) == 2 and canvas.selected == fresh[-1]       # primary last
        nodes = window.document.graph.nodes
        assert (nodes[fresh[0]].x, nodes[fresh[0]].y) == (origin[0] + 32.0, origin[1] + 32.0)
        assert (nodes[fresh[1]].x, nodes[fresh[1]].y) == (origin[2] + 32.0, origin[3] + 32.0)
        assert len(window.document._undo) == stack + 1
        assert load_graph(_settings, str(source)).nodes[fresh[0]].kind == "exposure"   # persisted

        QTest.keyClick(canvas, Qt.Key.Key_Z, ctrl)                    # Ctrl+Z / Ctrl+Shift+Z undo and redo
        assert window.wait_for_evaluation(5.0)
        assert fresh[0] not in window.document.graph.nodes
        QTest.keyClick(canvas, Qt.Key.Key_Z, ctrl | Qt.KeyboardModifier.ShiftModifier)
        assert window.wait_for_evaluation(5.0)
        assert fresh[0] in window.document.graph.nodes

        QTest.keyClick(canvas, Qt.Key.Key_V, ctrl)                    # a second paste steps +64 px
        assert window.wait_for_evaluation(5.0)
        again = canvas.selected_ids()
        assert len(again) == 2 and set(again).isdisjoint(fresh)
        nodes = window.document.graph.nodes
        assert (nodes[again[0]].x, nodes[again[0]].y) == (origin[0] + 64.0, origin[1] + 64.0)

        nodes_before = len(window.document.graph.nodes)               # focus elsewhere: the canvas stays out
        window.frame_spin.setFocus()
        QTest.keyClick(window.frame_spin, Qt.Key.Key_C, ctrl)
        QTest.keyClick(window.frame_spin, Qt.Key.Key_V, ctrl)
        assert len(window.document.graph.nodes) == nodes_before
        assert window.save_action.shortcut().toString() == "Ctrl+S"   # the standard shortcuts are untouched
        assert window.undo_action.shortcut().toString() == "Ctrl+Z"
    finally:
        clipboard.setMimeData(saved)


def test_canvas_paste_unmarked_text_ignored_and_malformed_rejected(compositor_window):
    """Unmarked clipboard text is ignored; malformed MIME payloads are refused with a status, mutating nothing."""
    from PySide6.QtCore import QMimeData
    from PySide6.QtWidgets import QApplication

    from fractalchemy.compositor.clipboard import MIME_TYPE, TEXT_PREFIX, selection_payload, serialize_payload

    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0)
    canvas.update()
    canvas.set_selection([exposure.id])
    messages: list[str] = []
    canvas.status.connect(messages.append)
    payload = selection_payload(graph, [exposure.id])
    text = serialize_payload(payload)
    clipboard = QApplication.clipboard()
    saved = clipboard.mimeData()
    ctrl = Qt.KeyboardModifier.ControlModifier
    try:
        canvas.setFocus()
        stack = len(window.document._undo)
        nodes_before = len(window.document.graph.nodes)

        clipboard.setText(json.dumps(payload))                        # plain JSON: ignored with a status
        messages.clear()
        QTest.keyClick(canvas, Qt.Key.Key_V, ctrl)
        assert len(window.document.graph.nodes) == nodes_before and len(window.document._undo) == stack
        assert any("no compositor nodes" in message for message in messages)

        mime = QMimeData()                                            # prefixed text without MIME: pastes
        mime.setText(TEXT_PREFIX + text)
        clipboard.setMimeData(mime)
        QTest.keyClick(canvas, Qt.Key.Key_V, ctrl)
        assert window.wait_for_evaluation(5.0)
        assert len(window.document.graph.nodes) == nodes_before + 1
        assert window.document.can_undo

        cycle = {"version": 1,
                 "nodes": [{"id": "a", "kind": "exposure", "x": 0.0, "y": 0.0, "params": {}, "title": "",
                            "muted": False},
                           {"id": "b", "kind": "blur", "x": 0.0, "y": 0.0, "params": {}, "title": "",
                            "muted": False}],
                 "links": [{"source": "a", "source_socket": "output", "target": "b", "target_socket": "input"},
                           {"source": "b", "source_socket": "output", "target": "a", "target_socket": "input"}]}
        protected = {"version": 1,
                     "nodes": [{"id": "v", "kind": "viewer", "x": 0.0, "y": 0.0, "params": {}, "title": "",
                                "muted": False}],
                     "links": []}
        for label, raw in (("invalid UTF-8", b"\xff\xfe not utf-8"),
                           ("invalid version", json.dumps({"version": 2, "nodes": [], "links": []}).encode()),
                           ("protected kind", json.dumps(protected).encode()),
                           ("cycle", json.dumps(cycle).encode())):
            mime = QMimeData()
            mime.setData(MIME_TYPE, raw)
            clipboard.setMimeData(mime)
            messages.clear()
            snapshot = window.document.graph.to_dict()
            undo_stack = len(window.document._undo)
            QTest.keyClick(canvas, Qt.Key.Key_V, ctrl)
            assert window.document.graph.to_dict() == snapshot, label          # nothing mutated …
            assert len(window.document._undo) == undo_stack, label
            assert any("Could not paste" in message for message in messages), label   # … and a status explains
    finally:
        clipboard.setMimeData(saved)


def test_copy_excludes_protected_and_paste_repeated_independent(compositor_window):
    """Copying a mixed selection keeps only the eligible node; repeated pastes stay independent."""
    from PySide6.QtWidgets import QApplication

    from fractalchemy.compositor.clipboard import MIME_TYPE, parse_selection_payload

    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0, {"gain": 2.5})
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    canvas.update()
    canvas.set_selection([graph.input_node().id, exposure.id, graph.viewer_node().id])
    messages: list[str] = []
    canvas.status.connect(messages.append)
    clipboard = QApplication.clipboard()
    saved = clipboard.mimeData()
    try:
        canvas.setFocus()
        QTest.keyClick(canvas, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        payload = parse_selection_payload(bytes(clipboard.mimeData().data(MIME_TYPE)).decode("utf-8"))
        assert [node["id"] for node in payload["nodes"]] == [exposure.id]   # only the eligible node copies
        assert any("Input" in message and "Output" in message and "skip" in message.lower()
                   for message in messages)

        first = None
        for offset in (32.0, 64.0):
            QTest.keyClick(canvas, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
            fresh = canvas.selected_ids()
            assert len(fresh) == 1
            node = window.document.graph.nodes[fresh[0]]
            assert (node.x, node.y) == (160.0 + offset, 320.0 + offset)
            assert node.params["gain"] == 2.5
            if first is not None:
                assert fresh[0] not in first                          # every paste is fresh
            first = fresh
        window.document.graph.nodes[first[0]].params["gain"] = 7.0   # pastes edit independently …
        assert graph.nodes[exposure.id].params["gain"] == 2.5        # … of the original
        assert window.wait_for_evaluation(5.0)
    finally:
        clipboard.setMimeData(saved)


def test_end_to_end_compositor_smoke_workflow_offscreen(test_transform, compositor_window, monkeypatch, tmp_path, qapp):
    """WP8-5: the full offscreen open→edit→frame→inspect→mute/paste→effect→graph→recover→save smoke flow."""
    from PySide6.QtWidgets import QApplication

    from fractalchemy.compositor.colour import srgb_to_linear

    window, _settings = compositor_window
    clipboard = QApplication.clipboard()
    saved_mime = clipboard.mimeData()
    saved_formats = list(saved_mime.formats()) if saved_mime is not None else None
    saved_text = saved_mime.text() if saved_mime is not None else None
    warnings: list = []
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    monkeypatch.setattr(window_module.QMessageBox, "question",
                        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("unexpected modal question")))
    try:
        source = write_png8(tmp_path / "source.png", (128, 128, 128, 255), size=(64, 48))
        window.open_with_path(source)
        graph = window.document.graph
        viewer = graph.viewer_node()
        exposure = window.document.add_node("exposure", 160.0, 120.0, {"gain": 2.0})
        blur = window.document.add_node("blur", 360.0, 120.0)
        time_node = window.document.add_node("time", 160.0, 380.0)
        ramp = window.document.add_node("color_ramp", 360.0, 380.0)
        second_viewer = window.document.add_viewer(620.0, 380.0)
        window.document.connect(graph.input_node().id, exposure.id)
        window.document.connect(exposure.id, blur.id)
        window.document.connect(blur.id, viewer.id)
        window.document.connect(time_node.id, ramp.id)
        window.document.connect(ramp.id, second_viewer.id)
        window.set_frame(3)
        assert window.evaluate_sync()
        assert window.document.graph.validate() == []
        raw_composite = window.composite.copy()
        expected_linear = float(srgb_to_linear(np.float32(128 / 255.0))) * 2.0
        assert raw_composite.shape == (48, 64, 4)
        np.testing.assert_allclose(raw_composite[..., :3], expected_linear, rtol=1e-4, atol=1e-6)
        np.testing.assert_allclose(raw_composite[..., 3], 1.0, atol=1e-6)
        ramp_composite = window._composites[second_viewer.id]
        assert ramp_composite.shape == (48, 64, 4)
        np.testing.assert_allclose(ramp_composite[..., :3], 1.0, atol=1e-6)   # frame 3 clipped to white

        # Inspect viewer action: B is the active raw composite, with the same dimensions and pixels.
        jobs = _job_spy(window)
        window.inspect_action.trigger()
        qapp.processEvents()
        assert window.inspect_viewer is not None and window.inspect_action.isChecked()
        assert not window.inspect_dialog.isModal()
        inspect_viewer = window.inspect_viewer
        assert inspect_viewer._images["B"].shape == raw_composite.shape
        np.testing.assert_array_equal(inspect_viewer._images["B"], raw_composite)
        expected_display = rgba_to_qimage(to_display_rgba8(raw_composite, window.display_transform))
        np.testing.assert_array_equal(_qimage_rgba(inspect_viewer.display_qimage("B")), _qimage_rgba(expected_display))
        assert jobs == []

        # Display transform switch: canvas and display saves change without scheduling a new job.
        before_canvas = _qimage_rgba(window.canvas.viewer_image(viewer.id))
        before_png = tmp_path / "display-before.png"
        display_png = tmp_path / "display.png"
        window._write(before_png, output_format("png"), SaveOptions(depth=16))
        combo = window.display_transform_combo
        combo.setCurrentIndex(combo.findData(test_transform))
        qapp.processEvents()
        assert window.display_transform == test_transform
        after_canvas = _qimage_rgba(window.canvas.viewer_image(viewer.id))
        assert not np.array_equal(after_canvas, before_canvas)
        np.testing.assert_array_equal(after_canvas, to_display_rgba8(raw_composite, test_transform))
        np.testing.assert_array_equal(_qimage_rgba(inspect_viewer.display_qimage("B")),
                                      to_display_rgba8(raw_composite, test_transform))
        window._write(display_png, output_format("png"), SaveOptions(depth=16))
        before_pixels, after_pixels = read_png16(before_png), read_png16(display_png)
        assert before_pixels.shape[:2] == after_pixels.shape[:2] == (48, 64)
        assert not np.array_equal(before_pixels[..., :3], after_pixels[..., :3])
        expected_u16 = to_display_uint16(raw_composite, test_transform)
        np.testing.assert_allclose(after_pixels[..., :3], expected_u16[..., :3], atol=1)
        assert jobs == []
        graph_at_png_save = window.document.graph.to_dict()
        assert window.inspect_action.isChecked()

        # Focused canvas Key_M mutes then unmutes the selected exposure: one undo step per actual change.
        canvas = window.canvas
        canvas.update()
        canvas.setFocus()
        canvas.set_selection([exposure.id])
        undo_steps = len(window.document._undo)
        QTest.keyClick(canvas, Qt.Key.Key_M)
        assert window.document.graph.nodes[exposure.id].muted
        assert len(window.document._undo) == undo_steps + 1
        assert window.wait_for_evaluation(5.0)
        QTest.keyClick(canvas, Qt.Key.Key_M)
        assert not window.document.graph.nodes[exposure.id].muted
        assert len(window.document._undo) == undo_steps + 2
        assert window.wait_for_evaluation(5.0)

        # Copy/paste selected exposure+blur with canvas focus: fresh ids and one undo step.
        canvas.set_selection([exposure.id, blur.id])
        canvas.setFocus()
        nodes_before = set(window.document.graph.nodes)
        undo_steps = len(window.document._undo)
        ctrl = Qt.KeyboardModifier.ControlModifier
        QTest.keyClick(canvas, Qt.Key.Key_C, ctrl)
        QTest.keyClick(canvas, Qt.Key.Key_V, ctrl)
        assert window.wait_for_evaluation(5.0)
        fresh = canvas.selected_ids()
        assert len(fresh) == 2 and set(fresh).isdisjoint(nodes_before)
        assert len(window.document._undo) == undo_steps + 1
        copied = window.document.graph.nodes
        assert [copied[node_id].kind for node_id in fresh] == ["exposure", "blur"]
        assert copied[fresh[0]].params["gain"] == 2.0
        window.document.undo()                                   # drop the disconnected copies; keep the graph valid
        assert window.wait_for_evaluation(5.0)
        assert set(window.document.graph.nodes) == nodes_before

        # Save Selection as Effect to tmp_path, then apply it through the Import Effect UI on another wire.
        canvas.set_selection([exposure.id, blur.id])
        effect_name_calls: list = []
        monkeypatch.setattr(window_module.QInputDialog, "getText",
                            lambda *args, **kwargs: effect_name_calls.append(args) or ("Smoke Effect", True))
        effect_target = tmp_path / "smoke-effect"
        monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName",
                            lambda *args, **kwargs: (str(effect_target), ""))
        graph_before = window.document.graph.to_dict()
        undo_steps = len(window.document._undo)
        window.save_selection_effect_action.trigger()
        effect_file = tmp_path / "smoke-effect.fxe.json"
        assert effect_file.exists() and effect_name_calls
        assert window.document.graph.to_dict() == graph_before
        assert len(window.document._undo) == undo_steps and warnings == []

        target_link = next(link for link in window.document.graph.links if link.target == viewer.id)
        assert canvas.select_link(target_link) is True
        assert window.import_effect_action.isEnabled()
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                            lambda *args, **kwargs: (str(effect_file), ""))
        graph_before_apply = window.document.graph.to_dict()
        nodes_before_apply = set(window.document.graph.nodes)
        undo_steps = len(window.document._undo)
        window.import_effect_action.trigger()
        assert window.wait_for_evaluation(5.0)
        inserted = [node_id for node_id in window.document.graph.nodes if node_id not in nodes_before_apply]
        assert len(inserted) == 2 and window.document.graph.validate() == []
        assert len(window.document._undo) == undo_steps + 1
        assert canvas.selected_ids() == inserted
        assert window.document.graph.to_dict() != graph_before_apply and warnings == []

        # Export .fcomp.json, reset to default, then import the exported graph round-trip.
        monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName",
                            lambda *args, **kwargs: (str(tmp_path / "smoke-graph"), ""))
        graph_before_export = window.document.graph.to_dict()
        window.export_graph_action.trigger()
        exported = tmp_path / "smoke-graph.fcomp.json"
        assert exported.exists()
        assert window.document.reset_to_default()
        assert window.wait_for_evaluation(5.0)
        assert window.document.graph.to_dict() != graph_before_export
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                            lambda *args, **kwargs: (str(exported), ""))
        window.import_graph_action.trigger()
        assert window.wait_for_evaluation(5.0)
        assert window.document.graph.to_dict() == graph_before_export
        assert window.document.graph.validate() == []

        # Recover the embedded graph from the saved PNG via the explicit UI action.
        monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                            lambda *args, **kwargs: (str(display_png), ""))
        undo_steps = len(window.document._undo)
        window.recover_graph_action.trigger()
        assert window.wait_for_evaluation(5.0)
        assert window.document.graph.to_dict() == graph_at_png_save
        assert window.document.graph.validate() == []
        assert len(window.document._undo) == undo_steps + 1
        assert window.statusBar().currentMessage().startswith("Recovered")

        # Save EXR depth 32 linear and PNG depth 16 LDR with recipe; verify dims, metadata and values.
        raw_composite = window.composite.copy()
        assert raw_composite.shape == (48, 64, 4)
        exr_path = tmp_path / "final-linear.exr"
        png_path = tmp_path / "final-display.png"
        for target, depth in ((exr_path, 32), (png_path, 16)):
            options = SaveOptions(depth=depth)
            monkeypatch.setattr(window_module, "CompositorSaveDialog",
                                lambda _default, _parent=None, t=target, o=options: _StubSaveDialog(t, o))
            window.save_as()
            assert target.exists()
        attrs = read_exr_attributes(exr_path)
        assert attrs["fractalchemy:colorspace"] == "linear Rec.709 / sRGB primaries; scene-linear float values"
        recipe_text = read_embedded_parameters(exr_path, "compositor")
        assert recipe_text is not None and "Fractalchemy compositor recipe" in recipe_text
        assert "Exposure" in recipe_text and "gain=" in recipe_text
        assert attrs["fractalchemy:recipe"] == recipe_text
        planes = read_exr_planes(exr_path)
        assert planes["R"].shape == (48, 64)
        assert "A" not in planes
        for channel in ("R", "G", "B"):
            np.testing.assert_allclose(planes[channel], expected_linear, rtol=1e-4, atol=1e-6)
        recovered_exr, exr_error = read_embedded_graph(exr_path)
        assert exr_error is None and recovered_exr.to_dict() == window.document.graph.to_dict()
        assert read_embedded_parameters(png_path, "compositor") == recipe_text
        png_pixels = read_png16(png_path)
        assert png_pixels.shape[:2] == (48, 64)
        expected_u16 = to_display_uint16(raw_composite, window.display_transform)
        np.testing.assert_allclose(png_pixels[..., :3], expected_u16[..., :3], atol=1)
        if png_pixels.shape[2] == 4:
            assert np.all(png_pixels[..., 3] == 65535)
        recovered_png, png_error = read_embedded_graph(png_path)
        assert png_error is None and recovered_png.to_dict() == window.document.graph.to_dict()
        assert warnings == []

        # No modal stalls, clean graph and no active timer/threads while the window is still open.
        assert window.document.graph.validate() == []
        assert not window._timer.isActive()
        assert window._worker_pool.activeThreadCount() == 0
        assert window.inspect_action.isChecked() and window.inspect_viewer is not None
    finally:
        clipboard.setMimeData(saved_mime)
    restored = clipboard.mimeData()
    assert (list(restored.formats()) if restored is not None else None) == saved_formats
    assert (restored.text() if restored is not None else None) == saved_text
