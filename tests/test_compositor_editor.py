"""The WP7-5 canvas multi-selection and the document batch move/remove APIs (pinned in
`plans/compositor-tests.md`): ordered selection with a primary, Ctrl/Shift/blank click gestures,
one-step batch drag and delete with protected-node skips, primary pruning, and the primary-only
duplicate policy."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt

from fractalchemy.compositor.document import CompositorDocument
from fractalchemy.compositor.graph import CompositorGraph
from tests.conftest import mouse_drag, mouse_press, mouse_release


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
