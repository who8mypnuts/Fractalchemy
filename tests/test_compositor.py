"""The compositor's Qt-free core: loading, the node processors, graph rules, evaluation, undo, persistence."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QSettings

from fractalchemy.compositor.document import CompositorDocument
from fractalchemy.compositor.evaluate import evaluate, linear_to_srgb, recipe, to_display_rgba8, to_display_uint16
from fractalchemy.compositor.graph import CompositorGraph, Link
from fractalchemy.compositor.images import ImageLoadError, load_image
from fractalchemy.compositor.io import load_graph, save_graph
from fractalchemy.compositor.nodes import default_params, process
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


# --- persistence ---------------------------------------------------------------------------------------------
def test_graphs_persist_per_source_path(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    first = CompositorGraph.default()
    first.add_node("blur", 0, 0, {"radius": 3.0})
    save_graph(settings, "/a/one.exr", first)
    save_graph(settings, "", CompositorGraph.default())
    assert len(load_graph(settings, "/a/one.exr").nodes) == 3
    assert len(load_graph(settings, "/a/two.exr").nodes) == 2                # an unseen path gets a fresh graph
    assert load_graph(settings, None).validate() == []
