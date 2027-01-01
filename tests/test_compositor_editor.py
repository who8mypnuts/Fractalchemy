"""The WP7-5 canvas multi-selection and the document batch move/remove APIs (pinned in
`plans/compositor-tests.md`): ordered selection with a primary, Ctrl/Shift/blank click gestures,
one-step batch drag and delete with protected-node skips, primary pruning, and the primary-only
duplicate policy."""

from __future__ import annotations

import copy
import json

import pytest
from PySide6.QtCore import QPointF, Qt

from fractalchemy.compositor.clipboard import TEXT_PREFIX, parse_selection_payload, selection_payload, \
    serialize_payload
from fractalchemy.compositor.document import CompositorDocument
from fractalchemy.compositor.effects import (VIRTUAL_INPUT_ID, VIRTUAL_INPUT_KIND, VIRTUAL_OUTPUT_ID,
                                             VIRTUAL_OUTPUT_KIND, load_effect_file)
from fractalchemy.compositor.graph import CompositorGraph, Link
from fractalchemy.compositor.io import load_graph
from tests.conftest import assert_compositor_clean, mouse_drag, mouse_press, mouse_release
from tests.test_compositor_window import _png8 as write_png8


def _press_point(canvas, node_id: str) -> QPointF:
    """A widget point on the node's title bar (a press there is never a parameter drag)."""
    rect = canvas.node_rect(canvas.document.graph.nodes[node_id])
    return canvas.world_to_screen(QPointF(rect.left() + 30, rect.top() + 12))


def _add_row(window, count: int = 3):
    """Add `count` unwired exposure nodes in a row below the default graph; returns their ids."""
    ids = []
    for index in range(count):
        node = window.document.add_node("exposure", 120.0 + 300.0 * index, 420.0)
        ids.append(node.id)
    window.canvas.update()
    return ids


# --- selection gestures ---------------------------------------------------------------------------------------------
def test_select_ctrl_shift_blank_click_and_primary_order(compositor_window):
    """Clicks build the ordered selection (primary last): plain replaces, Ctrl toggles, Shift appends/promotes."""
    window, _settings = compositor_window
    canvas = window.canvas
    a_id, b_id, c_id = _add_row(window)
    emitted: list = []
    canvas.selection_changed.connect(emitted.append)

    mouse_press(canvas, _press_point(canvas, a_id))                    # plain click on empty-ish canvas: only A
    mouse_release(canvas, _press_point(canvas, a_id))
    assert canvas.selected_ids() == [a_id] and canvas.selected == a_id

    ctrl = Qt.KeyboardModifier.ControlModifier
    shift = Qt.KeyboardModifier.ShiftModifier
    mouse_press(canvas, _press_point(canvas, b_id), modifiers=ctrl)    # Ctrl-click B: append as primary
    assert canvas.selected_ids() == [a_id, b_id]
    mouse_press(canvas, _press_point(canvas, c_id), modifiers=ctrl)    # Ctrl-click C: append as primary
    assert canvas.selected_ids() == [a_id, b_id, c_id]
    mouse_press(canvas, _press_point(canvas, b_id), modifiers=ctrl)    # Ctrl-click the middle member: remove it
    assert canvas.selected_ids() == [a_id, c_id] and canvas.selected == c_id
    mouse_press(canvas, _press_point(canvas, a_id), modifiers=shift)   # Shift-click a member: promote to the end
    assert canvas.selected_ids() == [c_id, a_id] and canvas.selected == a_id
    mouse_press(canvas, _press_point(canvas, b_id), modifiers=shift)   # Shift-click a non-member: append
    assert canvas.selected_ids() == [c_id, a_id, b_id] and canvas.selected == b_id
    mouse_press(canvas, _press_point(canvas, a_id))                    # plain click on a member: promote, keep all
    assert canvas.selected_ids() == [c_id, b_id, a_id] and canvas.selected == a_id
    assert [node.id for node in canvas.selected_nodes()] == [c_id, b_id, a_id]

    blank = canvas.world_to_screen(QPointF(1000.0, 700.0))             # a blank click clears everything
    mouse_press(canvas, blank)
    mouse_release(canvas, blank)
    assert canvas.selected_ids() == [] and canvas.selected is None

    canvas.set_selection([b_id, a_id])                                 # order preserved, primary last
    assert canvas.selected_ids() == [b_id, a_id] and canvas.selected == a_id
    before = list(emitted)
    canvas.set_selection([a_id, b_id], primary=a_id)                   # a provided primary moves to the end
    assert canvas.selected_ids() == [b_id, a_id] and canvas.selected == a_id
    assert emitted == before                                           # an unchanged selection emits nothing
    with pytest.raises(ValueError):
        canvas.set_selection([a_id, "ghost-1"])
    with pytest.raises(ValueError):
        canvas.set_selection([a_id, b_id], primary="ghost-1")
    with pytest.raises(ValueError):
        canvas.set_selection([], primary=a_id)
    assert canvas.selected_ids() == [b_id, a_id]                       # the refusals mutated nothing

    assert emitted == [a_id, b_id, c_id, c_id, a_id, b_id, a_id, None, a_id]   # one primary per transition

    link = window.document.graph.links[0]                              # node selection clears the selected link
    canvas.select_link(link)
    assert canvas.selected_link is link and canvas.selected is None
    mouse_press(canvas, _press_point(canvas, a_id))
    assert canvas.selected_link is None


# --- document.move_nodes -------------------------------------------------------------------------------------------
def test_document_move_nodes_batch_one_undo_noop_unknown_and_nonfinite():
    """One call moves every known node as a single undo step; no-ops, unknown ids and NaN/Inf are safe."""
    document = CompositorDocument()
    graph = document.graph
    a_id = graph.add_node("exposure", 100.0, 100.0).id
    b_id = graph.add_node("exposure", 300.0, 100.0).id
    calls: list[int] = []
    document.add_listener(lambda: calls.append(1))
    history = len(document._undo)

    assert document.move_nodes({a_id: (10.0, 20.0), b_id: (30.0, 40.0)})
    assert (graph.nodes[a_id].x, graph.nodes[a_id].y) == (10.0, 20.0)
    assert (graph.nodes[b_id].x, graph.nodes[b_id].y) == (30.0, 40.0)
    assert document.can_undo and len(document._undo) == history + 1 and len(calls) == 1
    document.undo()
    graph = document.graph                                        # undo/redo swap the graph object
    assert (graph.nodes[a_id].x, graph.nodes[a_id].y) == (100.0, 100.0)
    assert (graph.nodes[b_id].x, graph.nodes[b_id].y) == (300.0, 100.0)
    document.redo()
    graph = document.graph
    assert (graph.nodes[a_id].x, graph.nodes[a_id].y) == (10.0, 20.0)
    assert (graph.nodes[b_id].x, graph.nodes[b_id].y) == (30.0, 40.0)

    unchanged = len(document._undo)
    assert not document.move_nodes({a_id: (10.0, 20.0), b_id: (30.0, 40.0)})   # identical positions: no step
    assert len(document._undo) == unchanged and len(calls) == 3               # move, undo, redo so far

    assert document.move_nodes({a_id: (12.0, 20.0), b_id: (30.0, 40.0)})       # mixed: only the changed node
    assert graph.nodes[a_id].x == 12.0 and graph.nodes[b_id].x == 30.0

    assert document.move_nodes({"ghost-1": (0.0, 0.0), a_id: (14.0, 22.0)})    # unknown ids are skipped
    assert graph.nodes[a_id].x == 14.0 and graph.nodes[a_id].y == 22.0

    before = (graph.nodes[a_id].x, graph.nodes[a_id].y, graph.nodes[b_id].x, graph.nodes[b_id].y)
    stack = len(document._undo)
    for bad in ((float("nan"), 0.0), (float("inf"), 1.0), (1.0, float("-inf"))):
        with pytest.raises(ValueError):
            document.move_nodes({a_id: bad, b_id: (99.0, 99.0)})               # one bad pair refuses the batch
    assert (graph.nodes[a_id].x, graph.nodes[a_id].y, graph.nodes[b_id].x, graph.nodes[b_id].y) == before
    assert len(document._undo) == stack                                        # and records nothing


# --- the multi-drag gesture ----------------------------------------------------------------------------------------
def test_multi_drag_moves_all_selected_same_delta_one_undo_redo(compositor_window):
    """Dragging a multi-selection moves every selected node by the same world delta as one undo step."""
    window, _settings = compositor_window
    canvas = window.canvas
    a_id, b_id, c_id = _add_row(window)
    canvas.set_selection([a_id, b_id])
    nodes = window.document.graph.nodes
    start_xy = {node_id: (nodes[node_id].x, nodes[node_id].y) for node_id in (a_id, b_id, c_id)}
    undo_before = len(window.document._undo)

    start = _press_point(canvas, a_id)                       # press on member A: it is promoted to primary
    mouse_drag(canvas, start, start + QPointF(10.0, 15.0))
    for node_id in (a_id, b_id):
        assert nodes[node_id].x == pytest.approx(start_xy[node_id][0] + 10.0, abs=1e-6)
        assert nodes[node_id].y == pytest.approx(start_xy[node_id][1] + 15.0, abs=1e-6)
    assert (nodes[c_id].x, nodes[c_id].y) == start_xy[c_id]                     # the unselected node stays put
    assert canvas.selected_ids() == [b_id, a_id] and canvas.selected == a_id    # A promoted, both still selected
    assert len(window.document._undo) == undo_before + 1                        # one step for the whole drag

    window.document.undo()
    nodes = window.document.graph.nodes                           # undo/redo swap the graph object
    for node_id in (a_id, b_id):
        assert (nodes[node_id].x, nodes[node_id].y) == start_xy[node_id]
    window.document.redo()
    nodes = window.document.graph.nodes
    for node_id in (a_id, b_id):
        assert nodes[node_id].x == pytest.approx(start_xy[node_id][0] + 10.0, abs=1e-6)
        assert nodes[node_id].y == pytest.approx(start_xy[node_id][1] + 15.0, abs=1e-6)

    undo_after = len(window.document._undo)
    mouse_press(canvas, _press_point(canvas, b_id))          # a click without movement records no history
    mouse_release(canvas, _press_point(canvas, b_id))
    assert len(window.document._undo) == undo_after


# --- the multi-delete -----------------------------------------------------------------------------------------------
def test_multi_delete_one_undo_skips_protected_and_cleans_links(compositor_window):
    """Batch delete removes the selected nodes in one undo step, skipping Input and keeping one Output."""
    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    input_node = graph.input_node()
    default_viewer = graph.viewer_node()
    v1 = window.document.add_viewer(480.0, 420.0)
    v2 = window.document.add_viewer(720.0, 420.0)
    window.document.connect(input_node.id, v1.id)
    window.document.connect(input_node.id, v2.id)
    canvas.update()
    messages: list[str] = []
    canvas.status.connect(messages.append)

    assert window.document.remove_nodes(["ghost-1", "ghost-2"]) == []          # unknown ids: nothing recorded
    undo_before = len(window.document._undo)

    canvas.set_selection([input_node.id, v1.id, v2.id])
    canvas.delete_selected()
    assert v1.id not in graph.nodes and v2.id not in graph.nodes
    assert input_node.id in graph.nodes and default_viewer.id in graph.nodes   # protected nodes survive
    assert graph.validate() == []
    assert all(link.source in graph.nodes and link.target in graph.nodes for link in graph.links)
    assert len(window.document._undo) == undo_before + 1                       # one step for the whole delete
    assert "cannot be deleted" in messages[-1] and "Input" in messages[-1]

    window.document.undo()
    graph = window.document.graph                                 # undo swaps the graph object
    assert v1.id in graph.nodes and v2.id in graph.nodes                       # one undo restores both
    assert {link.source for link in graph.links if link.target == v1.id} == {input_node.id}

    canvas.set_selection([input_node.id, v1.id, v2.id])
    canvas.delete_selected()                                      # delete them again …
    assert v1.id not in graph.nodes and v2.id not in graph.nodes
    undo_before = len(window.document._undo)
    messages.clear()
    canvas.set_selection([input_node.id, default_viewer.id])      # … so only the last Output remains
    canvas.delete_selected()
    assert default_viewer.id in graph.nodes                        # the last Output cannot be removed
    assert len(window.document._undo) == undo_before               # and nothing was recorded
    assert "cannot be deleted" in messages[-1]

    middle = window.document.add_node("exposure", 200.0, 300.0)               # deleting a middle node cleans links
    extra_viewer = window.document.add_viewer(960.0, 420.0)
    window.document.connect(input_node.id, middle.id)
    window.document.connect(middle.id, extra_viewer.id)
    canvas.update()
    canvas.set_selection([middle.id])
    canvas.delete_selected()
    assert middle.id not in graph.nodes
    assert all(link.source in graph.nodes and link.target in graph.nodes for link in graph.links)


# --- primary pruning ------------------------------------------------------------------------------------------------
def test_primary_pruning_after_delete_undo_redo_replace_emits_once(compositor_window):
    """Selected ids that leave the graph are pruned (order kept, primary last or None) with at most one emit."""
    window, _settings = compositor_window
    canvas = window.canvas
    document = window.document
    graph = document.graph
    a_id = graph.add_node("exposure", 120.0, 420.0).id
    b_id = graph.add_node("exposure", 420.0, 420.0).id
    emitted: list = []
    canvas.selection_changed.connect(emitted.append)

    canvas.set_selection([a_id, b_id])                           # primary B
    document.remove_nodes([b_id])                                # B leaves: prune to [A], emit once
    assert canvas.selected_ids() == [a_id] and canvas.selected == a_id
    assert emitted[-1] == a_id and emitted.count(a_id) == 1
    document.remove_nodes([a_id])                                # A leaves: the selection empties, emit None once
    assert canvas.selected_ids() == [] and canvas.selected is None
    assert emitted[-1] is None

    emitted.clear()
    document.undo()                                              # undo restores nodes the selection never lost
    document.undo()
    assert canvas.selected_ids() == [] and emitted == []        # nothing to prune: no signal
    document.redo()                                             # replays A's removal; the empty selection stays
    assert canvas.selected_ids() == [] and emitted == []

    canvas.set_selection([a_id])                                 # only A is still in the graph
    replacement = CompositorGraph.from_dict(document.graph.to_dict())
    replacement.remove_node(a_id)
    emitted.clear()
    assert document.replace_graph(replacement)
    assert canvas.selected_ids() == [] and canvas.selected is None
    assert emitted == [None]                                     # prune on replace emits exactly once
    assert all(node_id in document.graph.nodes for node_id in canvas.selected_ids())

    emitted.clear()
    document.set_source_path("/tmp/another-source.png")         # the graph is unchanged: nothing prunes
    assert canvas.selected_ids() == [] and emitted == []


# --- duplicate policy ------------------------------------------------------------------------------------------------
def test_duplicate_selected_primary_only_and_single_node_api_preserved(compositor_window):
    """Duplicate copies only the primary node (offset +32,+32) and selects it as the sole selection."""
    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    a_id = graph.add_node("exposure", 120.0, 420.0, {"gain": 1.0}).id
    b_id = graph.add_node("exposure", 420.0, 420.0, {"gain": 2.0}).id
    canvas.update()
    messages: list[str] = []
    canvas.status.connect(messages.append)

    canvas.set_selection([a_id, b_id])                           # primary B
    canvas.duplicate_selected()
    fresh = [node for node in graph.nodes.values()
             if node.kind == "exposure" and node.id not in (a_id, b_id)]
    assert len(fresh) == 1 and fresh[0].kind == "exposure"
    copy = fresh[0]
    assert copy.params["gain"] == 2.0                            # B's parameters, not A's
    assert (copy.x, copy.y) == (graph.nodes[b_id].x + 32.0, graph.nodes[b_id].y + 32.0)
    assert canvas.selected_ids() == [copy.id] and canvas.selected == copy.id
    assert graph.nodes[a_id].params["gain"] == 1.0               # neither original changed
    assert (graph.nodes[b_id].x, graph.nodes[b_id].y) == (420.0, 420.0)

    canvas.set_selection([b_id, graph.input_node().id])          # the primary is the Input: not duplicable
    undo_before = len(window.document._undo)
    canvas.duplicate_selected()
    assert len(window.document._undo) == undo_before
    assert messages[-1] == "Only grading nodes can be duplicated"
    assert canvas.selected_ids() == [b_id, graph.input_node().id]

    canvas.select(a_id)                                          # the single-node API still works
    assert canvas.selected_ids() == [a_id]
    canvas.delete_selected()
    assert a_id not in graph.nodes and canvas.selected_ids() == []


# --- painting ---------------------------------------------------------------------------------------------------------
def test_multi_selection_paint_and_existing_canvas_tests_unchanged(compositor_window):
    """A multi-selection including a collapsed node paints (grab) cleanly and keeps the pinned state."""
    window, _settings = compositor_window
    canvas = window.canvas
    a_id, b_id, _c_id = _add_row(window)
    canvas.set_collapsed(a_id, True)
    canvas.set_selection([a_id, b_id])
    image = canvas.grab()
    assert image is not None and not image.isNull()
    assert canvas.selected_ids() == [a_id, b_id]
    assert canvas.is_collapsed(a_id) and a_id in canvas.selected_ids()


# --- WP7-6: mute/bypass ---------------------------------------------------------------------------------------------
def test_set_muted_many_one_undo_noop_order_and_protected(compositor_window):
    """Batch mute changes exactly the eligible, differing ids in unique input order as one undo step."""
    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 140.0, 320.0)
    blur = window.document.add_node("blur", 420.0, 320.0)
    gradient = window.document.add_node("gradient", 700.0, 420.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, blur.id)
    canvas.update()
    canvas.set_selection([exposure.id])
    calls: list[int] = []
    window.document.add_listener(lambda: calls.append(1))
    history = len(window.document._undo)

    changed = window.document.set_muted_many([blur.id, exposure.id, graph.input_node().id, "ghost-1"], True)
    assert changed == [blur.id, exposure.id]                 # unique input order, unknown/protected filtered
    assert graph.nodes[blur.id].muted and graph.nodes[exposure.id].muted
    assert not graph.nodes[gradient.id].muted                # not in the call: untouched
    assert window.document.can_undo and len(window.document._undo) == history + 1
    assert len(calls) == 1
    window.document.undo()
    graph = window.document.graph                            # undo swaps the graph object
    assert not graph.nodes[blur.id].muted and not graph.nodes[exposure.id].muted
    window.document.redo()
    graph = window.document.graph
    assert graph.nodes[blur.id].muted and graph.nodes[exposure.id].muted

    assert window.document.set_muted_many([blur.id, exposure.id], True) == []      # already muted: no-op
    assert len(window.document._undo) == history + 1 and len(calls) == 3           # no new step/listener
    assert window.document.set_muted_many([graph.input_node().id, graph.viewer_node().id], True) == []
    assert len(window.document._undo) == history + 1 and len(calls) == 3           # protected only: nothing

    assert window.document.set_muted_many([blur.id, blur.id, exposure.id], False) == [blur.id, exposure.id]
    assert not graph.nodes[blur.id].muted and not graph.nodes[exposure.id].muted   # duplicates applied once
    assert canvas.selected_ids() == [exposure.id]                                     # the selection is untouched


def test_painter_state_muted_collapsed_selectable_draggable_and_theme_safe(compositor_window):
    """painter_state exposes the exact painting state; muted nodes paint dimmed yet stay selectable/draggable."""
    from fractalchemy.themes import catalog
    from fractalchemy.widgets.theming import theme_manager

    window, _settings = compositor_window
    canvas = window.canvas
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 140.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    canvas.update()

    assert canvas.painter_state(exposure.id) == {"selected": False, "muted": False, "dimmed": False,
                                                 "collapsed": False}
    window.document.set_muted(exposure.id, True)
    state = canvas.painter_state(exposure.id)
    assert state["muted"] and state["dimmed"] and not state["selected"] and not state["collapsed"]
    canvas.set_collapsed(exposure.id, True)
    state = canvas.painter_state(exposure.id)
    assert state["collapsed"] and state["muted"] and state["dimmed"]

    manager = theme_manager()
    try:
        for name in ("Fractalchemy Light", "Fractalchemy Dark"):
            manager.apply(name, persist=False)
            canvas.repaint()
            assert not canvas.grab().isNull()               # muted + collapsed paints in both palettes
    finally:
        manager.apply(catalog.SYSTEM, persist=False)

    canvas.set_collapsed(exposure.id, False)
    before = (graph.nodes[exposure.id].x, graph.nodes[exposure.id].y)
    start = _press_point(canvas, exposure.id)
    mouse_drag(canvas, start, start + QPointF(24.0, 12.0))  # a muted node is still draggable
    assert canvas.selected == exposure.id
    moved = window.document.graph.nodes[exposure.id]
    assert moved.x == pytest.approx(before[0] + 24.0) and moved.y == pytest.approx(before[1] + 12.0)
    assert len(window.document._undo) >= 1                 # the drag is one undo step
    window.document.undo()
    assert window.document.graph.nodes[exposure.id].muted  # the drag undo keeps the mute
    window.document.undo()
    assert not window.document.graph.nodes[exposure.id].muted
    assert not canvas.painter_state(exposure.id)["dimmed"]  # … and the second undo restores the bright node


def test_mute_batch_history_and_existing_canvas_tests(compositor_window):
    """Every real mute change is one history step; no-ops record nothing and listeners only fire on changes."""
    window, _settings = compositor_window
    ids = [window.document.add_node(kind, 140.0 + 260.0 * index, 320.0).id
           for index, kind in enumerate(("exposure", "blur", "gamma"))]
    calls: list[int] = []
    window.document.add_listener(lambda: calls.append(1))
    stack = len(window.document._undo)

    assert window.document.set_muted_many(ids, True) == ids
    assert len(window.document._undo) == stack + 1 and len(calls) == 1
    assert window.document.set_muted_many(ids, True) == []                  # no-op: no step, no listener
    assert len(window.document._undo) == stack + 1 and len(calls) == 1
    window.document.undo()
    assert len(window.document._undo) == stack and len(calls) == 2
    assert window.document.redo()
    assert len(window.document._undo) == stack + 1 and len(calls) == 3
    assert window.document.set_muted_many([ids[0]], False) == [ids[0]]      # one node back: one more step
    assert len(window.document._undo) == stack + 2 and len(calls) == 4
    window.document.undo()
    window.document.undo()
    assert all(not window.document.graph.nodes[node_id].muted for node_id in ids)
    assert len(window.document._undo) == stack and len(calls) == 6


# --- WP7-7: copy/paste clipboard ------------------------------------------------------------------------------------
def _paste_base() -> dict:
    """A scratch payload: an exposure→blur chain plus a mask and an stmap for the link cases."""
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 100.0, 100.0, {"gain": 2.0})
    blur = graph.add_node("blur", 400.0, 100.0)
    mask = graph.add_node("noise_mask", 100.0, 400.0)
    stmap = graph.add_node("stmap", 400.0, 400.0)
    graph.connect(exposure.id, blur.id)
    return selection_payload(graph, [exposure.id, blur.id, mask.id, stmap.id])


def test_selection_payload_roundtrip_internal_links_external_drop_and_deep_copy():
    """The payload keeps only the selected non-protected nodes and their internal links, deeply copied."""
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 100.0, 200.0, {"gain": 2.0})
    blur = graph.add_node("blur", 400.0, 200.0)
    gradient = graph.add_node("gradient", 700.0, 500.0)
    second = graph.add_node("viewer", 1000.0, 200.0)
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, blur.id)
    graph.connect(blur.id, graph.viewer_node().id)
    graph.connect(gradient.id, second.id)

    payload = selection_payload(graph, [exposure.id, blur.id, gradient.id,
                                        graph.input_node().id, graph.viewer_node().id, second.id])
    assert set(payload) == {"version", "nodes", "links"} and payload["version"] == 1
    assert [node["id"] for node in payload["nodes"]] == [exposure.id, blur.id, gradient.id]
    for node in payload["nodes"]:
        assert set(node) == {"id", "kind", "x", "y", "params", "title", "muted"}
    assert payload["nodes"][0]["params"]["gain"] == 2.0
    assert payload["nodes"][0]["title"] == "" and payload["nodes"][0]["muted"] is False
    assert payload["links"] == [{"source": exposure.id, "source_socket": "output",
                                 "target": blur.id, "target_socket": "input"}]   # internal only

    snapshot = copy.deepcopy(payload)
    graph.nodes[exposure.id].params["gain"] = 9.0            # later graph edits never touch the payload
    graph.nodes[exposure.id].x = 999.0
    graph.nodes[exposure.id].title_override = "Renamed"
    graph.nodes[blur.id].muted = True
    assert payload == snapshot

    assert selection_payload(graph, [graph.input_node().id, graph.viewer_node().id, second.id]) is None
    mixed = selection_payload(graph, [exposure.id, graph.input_node().id])      # mixed: only the eligible node
    assert [node["id"] for node in mixed["nodes"]] == [exposure.id] and mixed["links"] == []
    assert mixed["nodes"][0]["x"] == 999.0 and mixed["nodes"][0]["params"]["gain"] == 9.0

    assert serialize_payload(payload) == serialize_payload(copy.deepcopy(payload))   # deterministic
    text = serialize_payload(payload)
    assert parse_selection_payload(text) == payload
    assert parse_selection_payload(TEXT_PREFIX + text) == payload


def test_parse_selection_payload_rejects_malformed_protected_cycle_and_bad_links():
    """Every malformed payload is refused by both the parser and paste_nodes, mutating nothing."""
    document = CompositorDocument()
    calls: list[int] = []
    document.add_listener(lambda: calls.append(1))
    base = _paste_base()
    ids = [node["id"] for node in base["nodes"]]

    def mutate(change):
        payload = copy.deepcopy(base)
        change(payload)
        return payload

    def node_entry(kind: str, params: dict) -> dict:
        return {"id": "extra-1", "kind": kind, "x": 0.0, "y": 0.0, "params": params, "title": "", "muted": False}

    cases = [
        ("bad JSON", "not json at all{"),
        ("non-dict", "[1, 2]"),
        ("extra top key", mutate(lambda p: p.update(extra=1))),
        ("missing links", mutate(lambda p: p.pop("links"))),
        ("version 0", mutate(lambda p: p.update(version=0))),
        ("version 2", mutate(lambda p: p.update(version=2))),
        ("version string", mutate(lambda p: p.update(version="1"))),
        ("version True", mutate(lambda p: p.update(version=True))),
        ("version missing", mutate(lambda p: p.pop("version"))),
        ("nodes not list", mutate(lambda p: p.update(nodes={}))),
        ("empty node id", mutate(lambda p: p["nodes"][0].update(id=""))),
        ("duplicate node id", mutate(lambda p: p["nodes"].append(copy.deepcopy(p["nodes"][0])))),
        ("unknown kind", mutate(lambda p: p["nodes"][0].update(kind="frobnicate"))),
        ("protected viewer", mutate(lambda p: p["nodes"][0].update(kind="viewer"))),
        ("protected input", mutate(lambda p: p["nodes"][0].update(kind="input"))),
        ("unknown param", mutate(lambda p: p["nodes"][0]["params"].update(nope=1))),
        ("param wrong type", mutate(lambda p: p["nodes"][0]["params"].update(gain="abc"))),
        ("param out of range", mutate(lambda p: p["nodes"][0]["params"].update(gain=100.0))),
        ("param bad colour", mutate(lambda p: p["nodes"].append(node_entry("color", {"color": "nope"})))),
        ("param bad enum", mutate(lambda p: p["nodes"].append(node_entry("resize", {"filter": "Cubic"})))),
        ("muted non-bool", mutate(lambda p: p["nodes"][0].update(muted="yes"))),
        ("title non-string", mutate(lambda p: p["nodes"][0].update(title=5))),
        ("x non-finite", mutate(lambda p: p["nodes"][0].update(x=float("nan")))),
        ("y infinite", mutate(lambda p: p["nodes"][0].update(y=float("inf")))),
        ("x bool", mutate(lambda p: p["nodes"][0].update(x=True))),
        ("x string", mutate(lambda p: p["nodes"][0].update(x="100"))),
        ("links not list", mutate(lambda p: p.update(links={}))),
        ("link missing field", mutate(lambda p: p["links"][0].pop("target_socket"))),
        ("link extra field", mutate(lambda p: p["links"][0].update(extra=1))),
        ("dangling endpoint", mutate(lambda p: p["links"].append(
            {"source": ids[0], "source_socket": "output", "target": "ghost", "target_socket": "input"}))),
        ("self-link", mutate(lambda p: p["links"].append(
            {"source": ids[0], "source_socket": "output", "target": ids[0], "target_socket": "input"}))),
        ("cycle", mutate(lambda p: p["links"].append(
            {"source": ids[1], "source_socket": "output", "target": ids[0], "target_socket": "input"}))),
        ("unknown socket", mutate(lambda p: p["links"][0].update(source_socket="nope"))),
        ("incompatible sockets", mutate(lambda p: p["links"].append(
            {"source": ids[2], "source_socket": "output", "target": ids[3], "target_socket": "vector"}))),
        ("duplicate target socket", mutate(lambda p: p["links"].extend([
            {"source": ids[0], "source_socket": "output", "target": ids[3], "target_socket": "input"},
            {"source": ids[2], "source_socket": "output", "target": ids[3], "target_socket": "input"}]))),
    ]

    failures: list[str] = []
    for label, bad in cases:
        text = bad if isinstance(bad, str) else json.dumps(bad)
        snapshot = document.graph.to_dict()
        stack, call_count = len(document._undo), len(calls)
        try:
            parse_selection_payload(text)
            failures.append(f"{label}: the parser accepted it")
        except ValueError:
            pass
        try:
            document.paste_nodes(bad)
            failures.append(f"{label}: paste_nodes accepted it")
        except ValueError:
            pass
        if document.graph.to_dict() != snapshot or len(document._undo) != stack or len(calls) != call_count:
            failures.append(f"{label}: a refused payload mutated the document")
    assert not failures

    empty = {"version": 1, "nodes": [], "links": []}
    assert parse_selection_payload(json.dumps(empty)) == empty
    stack, call_count = len(document._undo), len(calls)
    assert document.paste_nodes(empty) == []                   # empty: accepted, pastes nothing
    assert len(document._undo) == stack and len(calls) == call_count


def test_document_paste_nodes_fresh_ids_deep_copy_links_and_one_undo():
    """Paste allocates fresh ids, deep-copies, remaps the internal links and undoes as one step."""
    document = CompositorDocument()
    graph = document.graph
    exposure = graph.add_node("exposure", 100.0, 200.0, {"gain": 3.0})
    blur = graph.add_node("blur", 400.0, 200.0)
    exposure.title_override = "My Exposure"
    exposure.muted = True
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, blur.id)
    graph.connect(blur.id, graph.viewer_node().id)
    payload = selection_payload(graph, [exposure.id, blur.id])
    calls: list[int] = []
    document.add_listener(lambda: calls.append(1))
    before = document.graph.to_dict()
    stack = len(document._undo)

    fresh = document.paste_nodes(payload, (32.0, 32.0))
    assert len(fresh) == 2 and fresh[0] != fresh[1]
    nodes = document.graph.nodes
    assert (nodes[fresh[0]].x, nodes[fresh[0]].y) == (132.0, 232.0)
    assert (nodes[fresh[1]].x, nodes[fresh[1]].y) == (432.0, 232.0)
    assert nodes[fresh[0]].params == payload["nodes"][0]["params"]
    assert nodes[fresh[0]].params is not payload["nodes"][0]["params"]        # a deep copy
    assert nodes[fresh[0]].title_override == "My Exposure" and nodes[fresh[0]].muted
    assert nodes[fresh[1]].title_override == "" and not nodes[fresh[1]].muted
    pasted_links = [link for link in document.graph.links if link.source in fresh or link.target in fresh]
    assert [(link.source, link.target, link.source_socket, link.target_socket) for link in pasted_links] == \
        [(fresh[0], fresh[1], "output", "input")]                             # remapped, nothing external
    assert len(document._undo) == stack + 1 and len(calls) == 1               # one undo step, one listener call
    document.graph.topological_order()                                        # no cycles

    document.undo()
    assert document.graph.to_dict() == before and len(calls) == 2             # undo restores the exact graph
    document.redo()
    assert len(document._undo) == stack + 1 and len(calls) == 3

    payload["nodes"][0]["params"]["gain"] = 7.0                               # mutating the payload …
    assert document.graph.nodes[fresh[0]].params["gain"] == 3.0               # … never touches the paste
    document.graph.nodes[fresh[0]].params["gain"] = 5.0                       # and vice versa
    assert payload["nodes"][0]["params"]["gain"] == 7.0

    more = document.paste_nodes(payload, (64.0, 64.0))                        # a second paste: fresh again
    assert len(more) == 2 and set(more).isdisjoint(fresh)
    assert (document.graph.nodes[more[0]].x, document.graph.nodes[more[0]].y) == (164.0, 264.0)

    snapshot = document.graph.to_dict()
    stack, call_count = len(document._undo), len(calls)
    for bad in ({"version": 2, "nodes": [], "links": []},
                {"version": 1, "nodes": [{"id": "x"}], "links": []}):
        with pytest.raises(ValueError):
            document.paste_nodes(bad)
    assert document.graph.to_dict() == snapshot                               # bad payloads change nothing
    assert len(document._undo) == stack and len(calls) == call_count


# --- WP7-8: Save Selection as Effect ---------------------------------------------------------------------------------
def _save_stub_dialogs(monkeypatch, window_module, name_result=("", False), save_result=("", "")):
    """Stub the name/path dialogs and the warning box, recording every call; returns the four lists."""
    name_calls: list = []
    save_calls: list = []
    warnings: list = []
    monkeypatch.setattr(window_module.QInputDialog, "getText",
                        lambda *args, **kwargs: name_calls.append(args) or name_result)
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName",
                        lambda *args, **kwargs: save_calls.append(args) or save_result)
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    return name_calls, save_calls, warnings


def test_save_selection_effect_action_availability_cancel_and_wp6_assertion_update(compositor_window, monkeypatch,
                                                                                    tmp_path):
    """The action exists in both menus with no shortcut, follows the selection, and every cancel is silent."""
    from fractalchemy.ui.compositor import canvas as canvas_module
    from fractalchemy.ui.compositor import nodes as cells
    from fractalchemy.ui.compositor import window as window_module

    window, _settings = compositor_window
    canvas = window.canvas
    action = window.save_selection_effect_action
    assert action.text() == "Save Selection as Effect…" and action.shortcut().toString() == ""
    assert action in window.graph_menu.actions()
    assert not action.isEnabled()                                       # blank window: nothing selected

    source = write_png8(tmp_path / "source.png", (128, 64, 190, 255))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0)
    blur = window.document.add_node("blur", 460.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, blur.id)
    canvas.update()

    canvas.set_selection([exposure.id])
    assert action.isEnabled()
    canvas.set_selection([exposure.id, blur.id])
    assert action.isEnabled()
    blank = canvas.world_to_screen(QPointF(1000.0, 700.0))              # a blank click clears: disabled again
    mouse_press(canvas, blank)
    mouse_release(canvas, blank)
    assert not action.isEnabled()
    canvas.set_selection([graph.input_node().id])                       # protected-only still counts as a selection
    assert action.isEnabled()
    canvas.set_selection([])

    name_calls, save_calls, warnings = _save_stub_dialogs(monkeypatch, window_module)
    canvas.set_selection([exposure.id])
    snapshot = (window.document.graph.to_dict(), len(window.document._undo), tuple(canvas.selected_ids()))

    action.trigger()                                                    # name cancel: a silent no-op
    assert len(name_calls) == 1 and save_calls == [] and warnings == []
    monkeypatch.setattr(window_module.QInputDialog, "getText",
                        lambda *args, **kwargs: name_calls.append(args) or ("   ", True))
    action.trigger()                                                    # whitespace name: never reaches the save path
    assert len(name_calls) == 2 and save_calls == [] and warnings == []
    monkeypatch.setattr(window_module.QInputDialog, "getText",
                        lambda *args, **kwargs: name_calls.append(args) or ("My Effect", True))
    action.trigger()                                                    # path cancel: no file
    assert len(save_calls) == 1 and warnings == []
    assert not list(tmp_path.glob("*.fxe.json"))
    assert (window.document.graph.to_dict(), len(window.document._undo), tuple(canvas.selected_ids())) == snapshot

    menus: list = []
    real_menu = canvas_module.QMenu

    class CapturingMenu(real_menu):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            menus.append(self)

        def exec(self, *args, **kwargs):
            return None

    monkeypatch.setattr(canvas_module, "QMenu", CapturingMenu)
    cell = cells.node_rect(graph.nodes[exposure.id])
    canvas._context_menu(canvas.world_to_screen(cell.center()))         # the right-click selects the node first
    context_texts = [item.text() for item in menus[-1].actions()]
    assert "Save Selection as Effect…" in context_texts
    context_save = next(item for item in menus[-1].actions() if item.text() == "Save Selection as Effect…")
    assert context_save.isEnabled() and not context_save.shortcut().toString()
    context_save.trigger()                                              # the context action runs the same flow
    assert len(name_calls) == 4 and len(save_calls) == 2 and warnings == []   # (the "My Effect" stub still answers)
    assert not list(tmp_path.glob("*.fxe.json"))
    assert (window.document.graph.to_dict(), len(window.document._undo), tuple(canvas.selected_ids())) == snapshot


def test_save_multi_node_selection_writes_valid_fxe_and_reapply_one_undo(compositor_window, monkeypatch, tmp_path):
    """Saving exposure+blur writes exactly one valid .fxe.json and changes nothing; reapplying is one undo step."""
    from fractalchemy.ui.compositor import window as window_module

    window, settings = compositor_window
    source = write_png8(tmp_path / "source.png", (200, 120, 60, 255))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0, {"gain": 2.0})
    blur = window.document.add_node("blur", 460.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, blur.id)
    window.document.connect(blur.id, graph.viewer_node().id)
    canvas = window.canvas
    canvas.update()
    canvas.set_selection([exposure.id, blur.id])

    warnings: list = []
    monkeypatch.setattr(window_module.QInputDialog, "getText", lambda *args, **kwargs: ("Chain", True))
    target = tmp_path / "chain"
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(target), ""))
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    before = (graph.to_dict(), len(window.document._undo), tuple(canvas.selected_ids()), graph._counter,
              window._evaluation_generation)
    window.save_selection_as_effect()
    assert warnings == [] and window.statusBar().currentMessage().startswith("Saved effect")
    written = tmp_path / "chain.fxe.json"
    assert written.exists() and list(tmp_path.glob("*.fxe.json")) == [written]
    assert (graph.to_dict(), len(window.document._undo), tuple(canvas.selected_ids()), graph._counter,
            window._evaluation_generation) == before                    # the save touched nothing, evaluated nothing

    fragment = load_effect_file(written)
    assert fragment.validate() == [] and fragment.name == "Chain" and fragment.title == "Chain"
    real = [node for node in fragment.nodes if node.kind not in (VIRTUAL_INPUT_KIND, VIRTUAL_OUTPUT_KIND)]
    assert [node.kind for node in real] == ["exposure", "blur"]
    assert real[0].id == exposure.id and real[1].id == blur.id and real[0].params["gain"] == 2.0
    assert fragment.links == [Link(VIRTUAL_INPUT_ID, exposure.id, "output", "input"),
                              Link(exposure.id, blur.id, "output", "input"),
                              Link(blur.id, VIRTUAL_OUTPUT_ID, "output", "input")]

    link = next(item for item in graph.links if item.source == graph.input_node().id)
    assert canvas.select_link(link) is True                             # reapply through the Import Effect UI
    before_ids = set(graph.nodes)
    undo_before = len(window.document._undo)
    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(written), ""))
    window.import_effect_action.trigger()
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    inserted = [node_id for node_id in graph.nodes if node_id not in before_ids]
    assert len(inserted) == 2 and graph.validate() == [] and link not in graph.links
    assert canvas.selected_ids() == inserted and canvas.selected == inserted[-1]
    assert len(window.document._undo) == undo_before + 1
    assert load_graph(settings, source).to_dict() == graph.to_dict()   # the applied graph persisted

    window.undo_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert set(inserted).isdisjoint(window.document.graph.nodes)
    window.redo_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert set(inserted) <= set(window.document.graph.nodes)
    assert_compositor_clean(window)


def test_save_single_node_selection_valid_effect(compositor_window, monkeypatch, tmp_path):
    """A single well-fed node saves as a one-node effect; the save changes neither selection nor history."""
    from fractalchemy.ui.compositor import window as window_module

    window, _settings = compositor_window
    source = write_png8(tmp_path / "source.png", (90, 140, 200, 255))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0, {"gain": 1.5})
    blur = window.document.add_node("blur", 460.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, blur.id)
    window.document.connect(blur.id, graph.viewer_node().id)
    canvas = window.canvas
    canvas.update()
    canvas.set_selection([exposure.id])

    warnings: list = []
    monkeypatch.setattr(window_module.QInputDialog, "getText", lambda *args, **kwargs: ("One", True))
    target = tmp_path / "one"
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(target), ""))
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    before = (graph.to_dict(), len(window.document._undo), tuple(canvas.selected_ids()))
    window.save_selection_as_effect()
    assert warnings == [] and window.statusBar().currentMessage().startswith("Saved effect")
    assert (graph.to_dict(), len(window.document._undo), tuple(canvas.selected_ids())) == before

    fragment = load_effect_file(tmp_path / "one.fxe.json")
    assert fragment.validate() == [] and fragment.name == "One" and fragment.title == "One"
    real = [node for node in fragment.nodes if node.kind not in (VIRTUAL_INPUT_KIND, VIRTUAL_OUTPUT_KIND)]
    assert len(real) == 1 and real[0].kind == "exposure" and real[0].params["gain"] == 1.5
    assert fragment.links == [Link(VIRTUAL_INPUT_ID, exposure.id, "output", "input"),
                              Link(exposure.id, VIRTUAL_OUTPUT_ID, "output", "input")]

    link = next(item for item in graph.links if item.source == graph.input_node().id)
    assert canvas.select_link(link) is True
    inserted = window.apply_effect_fragment(fragment)
    assert inserted is not None and len(inserted) == 1
    graph = window.document.graph
    assert graph.validate() == [] and inserted[0] in graph.nodes
    assert canvas.selected_ids() == inserted


@pytest.mark.parametrize("case", ["input-alone", "viewer-alone", "protected-mix", "isolated-generator",
                                  "two-incoming", "two-outgoing", "disconnected-pair"])
def test_save_selection_invalid_boundary_protected_or_disconnected_no_mutation(compositor_window, monkeypatch,
                                                                                tmp_path, case):
    """Every invalid selection warns once with a reason, never reaches the name/path dialog, and mutates nothing."""
    from fractalchemy.ui.compositor import window as window_module

    window, _settings = compositor_window
    source = write_png8(tmp_path / "source.png", (60, 90, 120, 255))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    input_id, viewer_id = graph.input_node().id, graph.viewer_node().id
    if case == "input-alone":
        ids = [input_id]
    elif case == "viewer-alone":
        ids = [viewer_id]
    elif case == "protected-mix":
        exposure = window.document.add_node("exposure", 160.0, 320.0)
        window.document.connect(input_id, exposure.id)
        ids = [input_id, exposure.id]
    elif case == "isolated-generator":
        gradient = window.document.add_node("gradient", 160.0, 320.0)
        ids = [gradient.id]
    elif case == "two-incoming":
        mix = window.document.add_node("mix", 160.0, 320.0)
        first = window.document.add_node("gradient", -160.0, 240.0)
        second = window.document.add_node("gradient", -160.0, 420.0)
        window.document.connect(first.id, mix.id, None, "fg")
        window.document.connect(second.id, mix.id, None, "bg")
        window.document.connect(mix.id, viewer_id)
        ids = [mix.id]
    elif case == "two-outgoing":
        exposure = window.document.add_node("exposure", 160.0, 320.0)
        second_viewer = graph.add_node("viewer", 460.0, 480.0)
        window.document.connect(input_id, exposure.id)
        window.document.connect(exposure.id, viewer_id)
        window.document.connect(exposure.id, second_viewer.id)
        ids = [exposure.id]
    else:                                                                # disconnected-pair: two parallel chains
        first = window.document.add_node("exposure", 160.0, 240.0)
        second = window.document.add_node("exposure", 160.0, 420.0)
        window.document.connect(input_id, first.id)
        window.document.connect(input_id, second.id)
        ids = [first.id, second.id]
    canvas = window.canvas
    canvas.update()
    canvas.set_selection(ids)
    assert window.save_selection_effect_action.isEnabled()             # a selection exists: the action is enabled

    name_calls, save_calls, warnings = _save_stub_dialogs(monkeypatch, window_module,
                                                          name_result=("Name", True),
                                                          save_result=(str(tmp_path / "nope"), ""))
    snapshot = (graph.to_dict(), window.document.can_undo, graph._counter, tuple(canvas.selected_ids()))
    window.save_selection_effect_action.trigger()

    assert len(warnings) == 1                                          # exactly one warning, carrying the reason
    assert window.statusBar().currentMessage().startswith("Save selection failed")
    assert name_calls == [] and save_calls == []                       # step 2 stopped before any dialog
    assert not list(tmp_path.glob("*.fxe.json"))
    assert (graph.to_dict(), window.document.can_undo, graph._counter, tuple(canvas.selected_ids())) == snapshot


def test_saved_effect_selection_applies_and_selects_inserted_ids_and_undo(compositor_window, monkeypatch, tmp_path):
    """A saved file imports through the WP6-6 UI, selects its inserted nodes, and undoes as exactly one step."""
    from fractalchemy.ui.compositor import window as window_module

    window, settings = compositor_window
    source = write_png8(tmp_path / "source.png", (180, 180, 180, 255))
    window.open_with_path(source)
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    exposure = window.document.add_node("exposure", 160.0, 320.0, {"gain": 2.0})
    blur = window.document.add_node("blur", 460.0, 320.0)
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, blur.id)
    window.document.connect(blur.id, graph.viewer_node().id)
    canvas = window.canvas
    canvas.update()
    canvas.set_selection([exposure.id, blur.id])

    saved = tmp_path / "saved"
    warnings: list = []
    monkeypatch.setattr(window_module.QInputDialog, "getText", lambda *args, **kwargs: ("Saved Chain", True))
    monkeypatch.setattr(window_module.QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(saved), ""))
    monkeypatch.setattr(window_module.QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    undo_before_save = len(window.document._undo)
    window.save_selection_as_effect()
    assert warnings == [] and len(window.document._undo) == undo_before_save   # the save recorded no undo
    assert tuple(canvas.selected_ids()) == (exposure.id, blur.id)              # and kept the selection

    link = next(item for item in graph.links if item.source == exposure.id)
    assert canvas.select_link(link) is True
    pre_apply = window.document.graph.to_dict()
    before_ids = set(graph.nodes)
    monkeypatch.setattr(window_module.QFileDialog, "getOpenFileName",
                        lambda *args, **kwargs: (str(tmp_path / "saved.fxe.json"), ""))
    window.import_effect_action.trigger()
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    inserted = [node_id for node_id in graph.nodes if node_id not in before_ids]
    assert len(inserted) == 2 and graph.validate() == []
    assert canvas.selected_ids() == inserted and canvas.selected == inserted[-1]   # inserted, primary last
    assert len(window.document._undo) == undo_before_save + 1
    assert load_graph(settings, source).to_dict() == graph.to_dict()     # the graph persisted

    window.undo_action.trigger()                                         # undo reverts only the application
    assert window.wait_for_evaluation(5.0)
    assert window.document.graph.to_dict() == pre_apply
    assert set(inserted).isdisjoint(window.document.graph.nodes)
    window.redo_action.trigger()
    assert window.wait_for_evaluation(5.0)
    assert set(inserted) <= set(window.document.graph.nodes)
    assert len(window.document._undo) == undo_before_save + 1
    assert_compositor_clean(window)
