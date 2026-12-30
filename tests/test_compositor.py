"""The compositor's Qt-free core: loading, the node processors, graph rules, evaluation, undo, persistence."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QSettings

from fractalchemy.compositor.document import CompositorDocument
from fractalchemy.compositor.evaluate import (evaluate, evaluate_all, linear_to_srgb, recipe, to_display_rgba8,
                                              to_display_uint16)
from fractalchemy.compositor.graph import CompositorGraph, Link
from fractalchemy.compositor.images import ImageLoadError, load_image
from fractalchemy.compositor.io import (DISPLAY_TRANSFORM_KEY, delete_preset, load_display_transform, load_graph,
                                        load_presets, save_display_transform, save_graph, save_preset)
from fractalchemy.compositor.nodes import NODE_KINDS, EvalContext, default_params, process, process_node
from fractalchemy.render.exr import write_exr


def _pixels(*rgba: float) -> np.ndarray:
    return np.array(rgba, dtype=np.float32).reshape(1, 1, 4)


# --- loading -------------------------------------------------------------------------------------------------
def test_png_is_decoded_from_srgb_to_linear(tmp_path):
    path = tmp_path / "grey.png"
    Image.fromarray(np.array([[[128, 128, 128, 255]]], dtype=np.uint8), "RGBA").save(path)
    loaded = load_image(path)
    assert loaded.size_text == "1 × 1" and loaded.alpha == "straight" and not loaded.linear
    assert loaded.pixels.shape == (1, 1, 4)
    assert loaded.pixels[0, 0, 0] == pytest.approx(0.2158, abs=0.002)       # 128/255 through the inverse sRGB curve
    assert loaded.pixels[0, 0, 3] == pytest.approx(1.0)
    assert "sRGB" in loaded.colorspace


def test_16_bit_png_keeps_its_precision(tmp_path):
    path = tmp_path / "sixteen.png"
    Image.fromarray(np.array([[0, 65535]], dtype=np.uint16)).save(path)
    loaded = load_image(path)
    assert loaded.pixels[0, 0, 0] == pytest.approx(0.0) and loaded.pixels[0, 1, 0] == pytest.approx(1.0)
    assert loaded.pixels[0, 1, 3] == pytest.approx(1.0)                     # no alpha channel → opaque


def test_jpeg_has_no_alpha_and_stays_opaque(tmp_path):
    path = tmp_path / "photo.jpg"
    Image.fromarray(np.full((2, 2, 3), 200, dtype=np.uint8), "RGB").save(path, quality=95)
    loaded = load_image(path)
    assert loaded.alpha == "none" and np.all(loaded.pixels[..., 3] == 1.0)


def test_our_exr_attributes_are_the_authority_and_associated_alpha_is_unpremultiplied(tmp_path):
    path = tmp_path / "ours.exr"
    write_exr(path, {"R": np.full((1, 1), 0.125, np.float32), "G": np.full((1, 1), 0.125, np.float32),
                     "B": np.full((1, 1), 0.125, np.float32), "A": np.full((1, 1), 0.5, np.float32)},
              {"fractalchemy:colorspace": "linear Rec.709 / sRGB primaries", "fractalchemy:alpha": "associated (premultiplied)"})
    loaded = load_image(path)
    assert loaded.linear and loaded.alpha == "associated"
    assert loaded.channels == ("A", "B", "G", "R")
    assert loaded.pixels[0, 0, 0] == pytest.approx(0.25, abs=1e-6)          # 0.125 / 0.5
    assert loaded.colorspace.startswith("linear Rec.709")
    assert any("unpremultiplied" in note for note in loaded.notes)


def test_foreign_exr_is_assumed_associated_and_says_so(tmp_path):
    path = tmp_path / "foreign.exr"
    write_exr(path, {"R": np.full((1, 1), 0.5, np.float32), "G": np.full((1, 1), 0.5, np.float32),
                     "B": np.full((1, 1), 0.5, np.float32), "A": np.full((1, 1), 0.5, np.float32)})
    loaded = load_image(path)
    assert loaded.alpha == "associated" and loaded.pixels[0, 0, 0] == pytest.approx(1.0)
    assert any("foreign EXR" in note for note in loaded.notes)


def test_missing_file_is_an_image_load_error(tmp_path):
    with pytest.raises(ImageLoadError):
        load_image(tmp_path / "missing.png")


# --- processors ----------------------------------------------------------------------------------------------
def test_exposure_gamma_contrast_and_saturation():
    pixels = _pixels(0.25, 0.25, 0.25, 1.0)
    assert process("exposure", pixels, {"gain": 2.0})[0, 0, 0] == pytest.approx(0.5)
    assert process("gamma", pixels, {"exponent": 2.0})[0, 0, 0] == pytest.approx(0.5)     # v ** (1/2)
    assert process("contrast", pixels, {"amount": 2.0})[0, 0, 0] == pytest.approx(0.0)     # 0.5 + (-0.25)·2
    grey = process("saturation", pixels, {"amount": 0.0})
    assert np.allclose(grey[..., :3], grey[..., 0:1])                                     # desaturated is neutral


def test_blur_spreads_and_preserves_alpha():
    pixels = np.zeros((9, 9, 4), np.float32)
    pixels[4, 4] = (1.0, 1.0, 1.0, 1.0)
    out = process("blur", pixels, {"radius": 6.0})
    assert out[4, 4, 0] == pytest.approx(1.0)                             # blurred in premultiplied space: no dark fringe
    assert out[4, 4, 3] < 1.0 and out[4, 4, 3] > 0.0
    assert out[3, 4, 3] > 0.0 and out[5, 4, 3] == pytest.approx(out[3, 4, 3])
    assert process("blur", pixels, {"radius": 0.0}) is pixels


# --- graph ---------------------------------------------------------------------------------------------------
def test_default_graph_is_valid_and_has_one_input_and_viewer():
    graph = CompositorGraph.default()
    assert graph.validate() == []
    assert graph.input_node() is not None and graph.viewer_node() is not None
    assert graph.source_of(graph.viewer_node().id) == graph.input_node().id


def test_cycles_are_refused_at_connect_time():
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 100, 100)
    viewer = graph.viewer_node()
    graph.connect(exposure.id, viewer.id)
    graph.connect(graph.input_node().id, exposure.id)
    with pytest.raises(ValueError, match="cycle"):
        graph.connect(exposure.id, graph.input_node().id)                  # would close the loop


def test_validation_reports_missing_viewer_dangling_links_and_unwired_output():
    graph = CompositorGraph.default()
    viewer = graph.viewer_node()
    graph.disconnect(viewer.id)
    assert any("no input" in problem for problem in graph.validate())
    graph.links.append(Link("ghost", viewer.id))
    assert any("missing node" in problem for problem in graph.validate())
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    assert any("no Output" in problem for problem in graph.validate())


def test_input_and_viewer_cannot_be_removed():
    graph = CompositorGraph.default()
    with pytest.raises(ValueError):
        graph.remove_node(graph.input_node().id)
    with pytest.raises(ValueError):
        graph.remove_node(graph.viewer_node().id)
    node = graph.add_node("exposure", 0, 0)
    assert graph.remove_node(node.id)
    assert node.id not in graph.nodes


def test_connect_replaces_the_existing_input(tmp_path):
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 100, 100)
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, graph.viewer_node().id)
    assert len([link for link in graph.links if link.target == graph.viewer_node().id]) == 1
    assert graph.source_of(graph.viewer_node().id) == exposure.id


def test_serialisation_round_trips():
    graph = CompositorGraph.default()
    node = graph.add_node("gamma", 120, 40, {"exponent": 2.2})
    assert CompositorGraph.from_dict(graph.to_dict()).to_dict() == graph.to_dict()
    assert CompositorGraph.from_dict(graph.to_dict()).nodes[node.id].params["exponent"] == pytest.approx(2.2)


# --- evaluation ----------------------------------------------------------------------------------------------
def _chain_graph(kind: str, value: float) -> CompositorGraph:
    graph = CompositorGraph.default()
    node = graph.add_node(kind, 100, 100, {default_params(kind).popitem()[0]: value})
    graph.connect(graph.input_node().id, node.id)
    graph.connect(node.id, graph.viewer_node().id)
    return graph


def test_evaluate_runs_the_chain_and_returns_none_for_an_unwired_viewer():
    graph = _chain_graph("exposure", 2.0)
    out = evaluate(graph, _pixels(0.25, 0.25, 0.25, 1.0))
    assert out is not None and out[0, 0, 0] == pytest.approx(0.5)
    graph.disconnect(graph.viewer_node().id)
    assert evaluate(graph, _pixels(1, 1, 1, 1)) is None


def test_display_conversion_uses_the_srgb_curve():
    assert linear_to_srgb(np.array([0.0, 0.0031308, 0.5, 1.0], np.float32))[2] == pytest.approx(0.7354, abs=1e-3)
    display = to_display_uint16(_pixels(0.5, 0.5, 0.5, 1.0))
    assert display.dtype == np.uint16 and display[0, 0, 0] == pytest.approx(48192, abs=1)
    assert display[0, 0, 3] == 65535
    viewer = to_display_rgba8(_pixels(1.0, 0.0, 0.0, 1.0))
    assert viewer.dtype == np.uint8 and viewer[0, 0, 0] == 255 and viewer[0, 0, 1] == 0


def test_recipe_names_every_grading_step_in_order():
    graph = _chain_graph("exposure", 1.5)
    text = recipe(graph, "image.exr")
    assert "image.exr" in text and "Exposure" in text and "gain=1.5" in text


# --- WP4-4: Time emits the evaluation frame plus the stored offset -------------------------------------------------
def test_time_default_params_and_label_are_offset_zero():
    assert default_params("time") == {"frame": 0}
    spec = NODE_KINDS["time"].param("frame")
    assert spec is not None
    assert spec.name == "frame"                                        # the serialised key is retained for migration
    assert spec.label == "Offset"
    assert spec.default == 0 and spec.minimum == 0 and spec.maximum == 100000   # bounds unchanged from the old Frame
    assert spec.step == 1 and spec.kind == "int"
    # A fresh default node at evaluation frame 0 emits 0, not the old default of 1.
    output = process_node("time", {}, default_params("time"), EvalContext(4, 3, frame=0))["output"]
    assert output.array.shape == (3, 4) and output.array.dtype == np.float32 and not output.array.any()


def test_time_emits_context_frame_plus_stored_offset():
    # Offset 5 at evaluation frame 10 emits 15 everywhere, at the context domain.
    output = process_node("time", {}, {"frame": 5}, EvalContext(width=8, height=6, frame=10))["output"]
    assert output.array.shape == (6, 8) and output.array.dtype == np.float32
    np.testing.assert_array_equal(output.array, np.full((6, 8), 15.0, dtype=np.float32))
    # Offset 0: frame 0 emits 0 (not the old 1), frame 7 emits 7.
    np.testing.assert_array_equal(process_node("time", {}, {"frame": 0}, EvalContext(8, 6, frame=0))["output"].array,
                                  np.zeros((6, 8), dtype=np.float32))
    np.testing.assert_array_equal(process_node("time", {}, {"frame": 0}, EvalContext(8, 6, frame=7))["output"].array,
                                  np.full((6, 8), 7.0, dtype=np.float32))
    # Processor arithmetic is unrestricted: any numeric offset/frame (ParamSpec clamps UI controls only).
    negative = process_node("time", {}, {"frame": -3}, EvalContext(8, 6, frame=2))["output"].array
    np.testing.assert_allclose(negative, -1.0, atol=1e-6)
    fractional = process_node("time", {}, {"frame": 2.5}, EvalContext(8, 6, frame=4))["output"].array
    np.testing.assert_allclose(fractional, 6.5, atol=1e-6)
    # The stored parameter no longer overrides the context frame — the two add up.
    combined = process_node("time", {}, {"frame": 3}, EvalContext(8, 6, frame=4))["output"].array
    np.testing.assert_array_equal(combined, np.full((6, 8), 7.0, dtype=np.float32))


def test_time_drives_downstream_output_with_evaluation_frame():
    graph = CompositorGraph()
    time = graph.add_node("time", 0, 0)
    ramp = graph.add_node("color_ramp", 160, 0)
    viewer = graph.add_node("viewer", 320, 0)
    graph.connect(time.id, ramp.id)
    graph.connect(ramp.id, viewer.id)
    source = _pixels(0.5, 0.5, 0.5, 1.0)
    black = np.array([[[0.0, 0.0, 0.0, 1.0]]], dtype=np.float32)
    white = np.array([[[1.0, 1.0, 1.0, 1.0]]], dtype=np.float32)

    np.testing.assert_allclose(evaluate(graph, source, frame=0), black, atol=1e-5)   # scalar 0 -> black
    np.testing.assert_allclose(evaluate(graph, source, frame=1), white, atol=1e-5)   # scalar 1 -> white
    np.testing.assert_allclose(evaluate(graph, source, frame=10), white, atol=1e-5)  # 10 clips to 1 -> white

    graph.set_param(time.id, "frame", 5)                                              # offset 5 at frame 2 -> 7 -> white
    np.testing.assert_allclose(evaluate(graph, source, frame=2), white, atol=1e-5)
    results = evaluate_all(graph, source, frame=1)                                    # evaluate_all threads the frame too
    np.testing.assert_allclose(results[viewer.id], white, atol=1e-5)


def test_recipe_shows_time_offset_not_frame_default():
    graph = CompositorGraph()
    time = graph.add_node("time", 0, 0)
    viewer = graph.add_node("viewer", 200, 0)
    graph.connect(time.id, viewer.id)
    lines = recipe(graph).splitlines()
    assert "- Time: frame=0" in lines                       # a default node renders its offset, never the old 1
    assert "- Time: frame=1" not in lines
    graph.set_param(time.id, "frame", 5)
    assert "- Time: frame=5" in recipe(graph).splitlines()
    graph.set_param(time.id, "frame", 7)                    # saved values render unchanged under the retained key
    assert "- Time: frame=7" in recipe(graph).splitlines()


def test_time_domain_shape_follows_context():
    # The scalar field follows the context domain even when a resized branch sits elsewhere in the graph.
    source = np.zeros((6, 8, 4), dtype=np.float32)
    source[..., 3] = 1.0
    graph = CompositorGraph.default()
    resize = graph.add_node("resize", 160, 0, {"width": 16, "height": 12})
    graph.connect(graph.input_node().id, resize.id)
    graph.connect(resize.id, graph.viewer_node().id)
    time = graph.add_node("time", 160, 160)
    time_viewer = graph.add_node("viewer", 320, 160)
    graph.connect(time.id, time_viewer.id)

    results = evaluate_all(graph, source, frame=3)
    image = results[time_viewer.id]
    assert image is not None and image.shape == (6, 8, 4)      # the context domain (H, W), not the resized (12, 16)
    assert image.dtype == np.float32
    np.testing.assert_array_equal(image[..., 0], np.full((6, 8), 3.0, dtype=np.float32))

    standalone = process_node("time", {}, {"frame": 0}, EvalContext(width=8, height=6, frame=2))["output"].array
    assert standalone.shape == (6, 8) and standalone.dtype == np.float32


# --- document: gesture undo -----------------------------------------------------------------------------------
def test_a_drag_is_one_undo_step_and_redo_restores_it():
    document = CompositorDocument()
    node = document.add_node("exposure", 10, 10)
    assert document.can_undo
    document.begin_gesture()
    for x in range(11, 20):
        document.move_node(node.id, float(x), 10.0)
    document.end_gesture()
    assert document.graph.nodes[node.id].x == 19.0
    assert document.undo() and document.graph.nodes[node.id].x == 10.0      # the whole drag gone
    assert document.redo() and document.graph.nodes[node.id].x == 19.0


def test_a_slider_sweep_is_one_step_and_noop_edits_record_nothing():
    document = CompositorDocument()
    node = document.add_node("gamma", 10, 10)
    undo_before = len(document._undo)
    document.set_param(node.id, "exponent", 1.5)                            # one discrete entry: one step
    assert len(document._undo) == undo_before + 1
    document.begin_gesture()
    for value in (1.6, 1.7, 1.8):
        document.set_param(node.id, "exponent", value)
    document.end_gesture()
    assert len(document._undo) == undo_before + 2
    assert not document.set_param(node.id, "exponent", 1.8)                # no change → no step
    assert len(document._undo) == undo_before + 2


def test_listeners_fire_on_edit_undo_and_redo():
    document = CompositorDocument()
    calls = []
    document.add_listener(lambda: calls.append(1))
    node = document.add_node("contrast", 0, 0)
    document.set_param(node.id, "amount", 2.0)
    document.undo()
    document.redo()
    assert len(calls) == 4


def test_setting_a_new_source_keeps_the_graph_and_its_history():
    """WP4-6 ledger: the graph is kept across a source switch, but the undo history is now cleared.

    The old behaviour (history kept) was an intentional fix per the D8/plan decision recorded in
    `plans/compositor-tasks.md`; the node setup still follows the new path and persists there.
    """
    document = CompositorDocument()
    node = document.add_node("gamma", 0, 0)
    calls = []
    document.add_listener(lambda: calls.append(1))
    document.set_source_path("/renders/other.exr")
    assert document.source_path == "/renders/other.exr"
    assert node.id in document.graph.nodes                              # the graph is kept
    assert not document.can_undo and not document.can_redo              # ... but the history is cleared (WP4-6)
    assert len(calls) == 1
    document.set_source_path("/renders/other.exr")
    assert len(calls) == 1                                              # the same path changes nothing


# --- WP4-6: a source switch starts a fresh edit session -----------------------------------------------------------
def test_set_source_path_keeps_graph_and_clears_undo_redo_and_notifies():
    document = CompositorDocument()
    document.set_source_path("/renders/a.exr")
    exposure = document.add_node("exposure", 100, 0)
    document.connect(document.graph.input_node().id, exposure.id)
    document.connect(exposure.id, document.graph.viewer_node().id)
    assert document.can_undo
    document.undo()                                          # build a redo stack as well
    assert document.can_redo
    before = document.graph.to_dict()
    calls = []
    document.add_listener(lambda: calls.append(1))

    document.set_source_path("/renders/b.exr")

    assert document.source_path == "/renders/b.exr"
    assert exposure.id in document.graph.nodes               # the node setup remains, same id/params/links
    assert document.graph.to_dict() == before
    assert not document.can_undo and not document.can_redo
    assert len(calls) == 1                                   # the switch notifies exactly once
    assert document.undo() is False                          # nothing from source A can be restored
    assert document.redo() is False
    assert document.graph.to_dict() == before
    fresh = document.add_node("gamma", 200, 100)             # edits on the new history work again
    assert document.can_undo
    assert document.undo() is True
    assert fresh.id not in document.graph.nodes


def test_set_source_path_same_path_is_noop_keeps_history():
    document = CompositorDocument()
    document.set_source_path("/renders/a.exr")
    document.add_node("exposure", 0, 0)
    assert document.can_undo
    calls = []
    document.add_listener(lambda: calls.append(1))

    document.set_source_path("/renders/a.exr")               # the exact same string: early return

    assert len(calls) == 0                                   # the listener is not called
    assert document.can_undo and not document.can_redo
    assert document.redo() is False
    document.undo()
    assert document.can_redo                                 # the history still works
    pending = len(calls)                                     # the undo itself announced one change

    document.set_source_path("./renders/../renders/a.exr")   # not the exact same string: a real switch
    assert len(calls) == pending + 1 and not document.can_undo   # exact string comparison, as before


def test_set_source_path_closes_pending_gesture_safely():
    document = CompositorDocument()
    document.set_source_path("/renders/a.exr")
    exposure = document.add_node("exposure", 0, 0)
    document.begin_gesture()
    document.set_param(exposure.id, "gain", 2.0)             # inside the gesture: one step recorded so far
    assert document.can_undo
    document.set_source_path("/renders/b.exr")               # the switch closes the gesture mid-flight

    assert not document._gesture and not document._gesture_recorded
    assert not document.can_undo
    document.end_gesture()                                   # safe to call though the switch closed it
    assert not document._gesture and not document._gesture_recorded

    document.set_param(exposure.id, "gain", 3.0)             # a fresh edit records normally on the new history
    assert document.can_undo
    assert document.undo() is True
    assert document.graph.nodes[exposure.id].params["gain"] == pytest.approx(2.0)


def test_replace_graph_and_set_graph_also_clear_history():
    document = CompositorDocument()
    document.set_source_path("/renders/a.exr")
    document.add_node("exposure", 0, 0)
    assert document.can_undo

    # set_graph replaces graph and source in one go and resets the whole history.
    other = CompositorGraph.default()
    other.add_node("invert", 50, 50)
    document.set_graph(other, "/renders/b.exr")
    assert document.source_path == "/renders/b.exr"
    assert not document.can_undo and not document.can_redo
    assert document.undo() is False and document.redo() is False
    calls = []
    document.add_listener(lambda: calls.append(1))
    document.set_graph(CompositorGraph.default())
    assert len(calls) == 1                                   # listeners fire as before

    # replace_graph keeps its pinned one-undo-step semantics (a preset load is undoable); undoing
    # that step restores the previous graph, so the fresh history works from there.
    document.add_node("gamma", 0, 0)
    assert document.can_undo
    assert document.replace_graph(CompositorGraph.default()) is True
    assert document.can_undo and not document.can_redo
    assert document.undo() is True
    assert any(node.kind == "gamma" for node in document.graph.nodes.values())


def test_a_new_node_inserted_on_a_link_rewires_both_sides_in_one_step():
    document = CompositorDocument()
    graph = document.graph
    link = graph.incoming(graph.viewer_node().id)
    undo_before = len(document._undo)
    node = document.insert_on_link(link, "gamma", 200, 200)
    assert node is not None and node.kind == "gamma"
    assert graph.source_of(node.id) == graph.input_node().id
    assert graph.source_of(graph.viewer_node().id) == node.id
    assert link not in graph.links and graph.validate() == []
    assert len(document._undo) == undo_before + 1
    assert document.undo()
    assert document.graph.source_of(document.graph.viewer_node().id) == document.graph.input_node().id


def test_an_existing_unwired_node_can_be_spliced_but_a_wired_one_cannot():
    document = CompositorDocument()
    graph = document.graph
    node = document.add_node("contrast", 200, 200)
    link = graph.incoming(graph.viewer_node().id)
    assert document.splice_on_link(link, node.id)
    assert graph.source_of(node.id) == graph.input_node().id
    assert graph.source_of(graph.viewer_node().id) == node.id
    assert graph.validate() == []
    other = document.add_node("gamma", 400, 200)
    document.connect(node.id, other.id)
    assert not document.splice_on_link(graph.incoming(graph.viewer_node().id), other.id)
    assert graph.source_of(graph.viewer_node().id) == node.id


def test_a_stale_link_or_a_protected_kind_is_refused_without_changing_the_graph():
    document = CompositorDocument()
    graph = document.graph
    stale = graph.incoming(graph.viewer_node().id)
    graph.remove_link(stale)
    before = graph.to_dict()
    assert document.insert_on_link(stale, "blur", 0, 0) is None
    assert graph.to_dict() == before
    assert document.insert_on_link(Link(graph.input_node().id, graph.viewer_node().id), "input", 0, 0) is None
    assert graph.to_dict() == before


def test_cutting_several_links_is_one_undo_step_and_one_notification():
    document = CompositorDocument()
    graph = document.graph
    exposure = document.add_node("exposure", 100, 100)
    gamma = document.add_node("gamma", 200, 200)
    document.connect(graph.input_node().id, exposure.id)
    document.connect(exposure.id, gamma.id)
    document.connect(gamma.id, graph.viewer_node().id)
    calls = []
    document.add_listener(lambda: calls.append(1))
    links = list(graph.links)
    undo_before = len(document._undo)
    assert document.remove_links(links) == len(links)
    assert graph.links == [] and len(document._undo) == undo_before + 1 and len(calls) == 1
    assert document.undo()
    assert len(document.graph.links) == len(links)


# --- persistence ---------------------------------------------------------------------------------------------
def test_display_transform_setting_defaults_saves_and_round_trips(qapp, tmp_path, test_transform):
    path = tmp_path / "colour.ini"
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    assert load_display_transform(settings) == "srgb"
    assert settings.value(DISPLAY_TRANSFORM_KEY, None) in ("", None)

    save_display_transform(settings, test_transform)
    settings.sync()
    assert settings.value(DISPLAY_TRANSFORM_KEY) == test_transform
    assert load_display_transform(QSettings(str(path), QSettings.Format.IniFormat)) == test_transform

    save_display_transform(settings, "srgb")
    settings.sync()
    assert load_display_transform(QSettings(str(path), QSettings.Format.IniFormat)) == "srgb"

    graph = CompositorGraph.default()
    save_graph(settings, "/a/one.exr", graph)
    save_preset(settings, "warm", graph)
    assert load_graph(settings, "/a/one.exr").to_dict() == graph.to_dict()
    assert list(load_presets(settings)) == ["warm"]


def test_malformed_display_transform_setting_falls_back_silently(qapp, tmp_path):
    path = tmp_path / "colour.ini"
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    for raw in ("bogus", "", "123", 123, ["not", "a", "transform"], "test-invert"):
        settings.setValue(DISPLAY_TRANSFORM_KEY, raw)
        settings.sync()
        before = path.read_bytes()
        assert load_display_transform(settings) == "srgb"
        assert path.read_bytes() == before


def test_io_module_constants_are_additive():
    from fractalchemy.compositor import io

    assert io.GRAPHS_KEY == "compositor/graphs"
    assert io.PRESETS_KEY == "compositor/presets"
    assert io.DISPLAY_TRANSFORM_KEY == "compositor/display_transform"


def test_graphs_persist_per_source_path(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    first = CompositorGraph.default()
    first.add_node("blur", 0, 0, {"radius": 3.0})
    save_graph(settings, "/a/one.exr", first)
    save_graph(settings, "", CompositorGraph.default())
    assert len(load_graph(settings, "/a/one.exr").nodes) == 3
    assert len(load_graph(settings, "/a/two.exr").nodes) == 2                # an unseen path gets a fresh graph
    assert load_graph(settings, None).validate() == []


def test_named_presets_round_trip_and_are_independent_of_source_paths(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 200, 300, {"gain": 2.0})
    gamma = graph.add_node("gamma", 320, 300, {"exponent": 1.4})
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, gamma.id)
    graph.connect(gamma.id, graph.viewer_node().id)

    save_preset(settings, "  Warm look  ", graph)
    presets = load_presets(settings)
    assert list(presets) == ["Warm look"]
    loaded = presets["Warm look"]
    assert loaded.nodes[exposure.id].params["gain"] == pytest.approx(2.0)
    assert loaded.nodes[gamma.id].params["exponent"] == pytest.approx(1.4)
    assert loaded.links == graph.links
    assert delete_preset(settings, "Warm look") and load_presets(settings) == {}
    assert not delete_preset(settings, "Warm look")


def test_preset_round_trip_preserves_v3_metadata(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "v3.ini"), QSettings.Format.IniFormat)
    graph = CompositorGraph.default()
    graph.title = "Look with metadata"
    exposure = graph.add_node("exposure", 200.5, 300.5, {"gain": 1.25})
    exposure.title_override = "Warm grade"
    exposure.muted = True
    graph.connect(graph.input_node().id, exposure.id, "output", "input")
    graph.connect(exposure.id, graph.viewer_node().id, "output", "input")
    save_preset(settings, "Metadata look", graph)
    loaded = load_presets(settings)["Metadata look"]
    assert loaded.title == "Look with metadata"
    assert loaded.nodes[exposure.id].title_override == "Warm grade"
    assert loaded.nodes[exposure.id].muted is True
    assert loaded.to_dict() == graph.to_dict()
    assert graph.copy().to_dict() == graph.to_dict()


def test_replacing_the_graph_is_one_undo_step():
    document = CompositorDocument()
    replacement = CompositorGraph.default()
    node = replacement.add_node("contrast", 300, 300)
    assert document.replace_graph(replacement)
    assert node.id in document.graph.nodes and len(document._undo) == 1
    assert document.undo() and node.id not in document.graph.nodes
    assert not document.replace_graph(document.graph.copy())                # an identical graph records nothing
