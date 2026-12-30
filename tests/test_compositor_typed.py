"""The compositor's typed sockets, multi-port nodes, multi-viewer evaluation and node library.

The legacy single-image API is covered by `test_compositor.py`; this file pins the wider contract:
typed links with safe implicit conversions only, several inputs and outputs per node, several Output
nodes, generators at the project resolution, v1 graph migration, and a broad node library whose every
kind actually runs.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fractalchemy.compositor import (CompositorDocument, CompositorGraph, EvaluationDiagnostic, EvaluationError,
                                     GraphEvaluator, GraphNode, Link, evaluate, evaluate_all, is_spliceable,
                                     parse_graph_strict, recipe, required_inputs, sockets_compatible)
from fractalchemy.compositor import images as compositor_images
from fractalchemy.compositor.graph import CompositorGraph as GraphAlias
from fractalchemy.compositor.images import load_image
from fractalchemy.compositor.nodes import (ADDABLE_KINDS, NODE_KINDS, EvalContext, SocketType, default_params,
                                           image_value, mask_value, process_node, scalar_value, vector_value)
from fractalchemy.compositor.nodes import is_spliceable as nodes_is_spliceable
from fractalchemy.compositor.nodes import required_inputs as nodes_required_inputs


def _pixels(value: float = 0.25, size: tuple[int, int] = (16, 12)) -> np.ndarray:
    """A flat image of `value` in every channel; `size` is (width, height) like PIL / the image API."""
    width, height = size
    return np.full((height, width, 4), value, np.float32)


def _chain(graph: CompositorGraph, kind: str, params: dict | None = None, x: float = 200.0):
    node = graph.add_node(kind, x, 100.0, params)
    return node


# --- the library ----------------------------------------------------------------------------------------------
def test_the_library_is_broad_and_every_kind_has_a_processor():
    assert len(NODE_KINDS) >= 100
    categories = {kind.category for kind in NODE_KINDS.values()}
    assert {"Source", "Colour", "Filter", "Transform", "Channels", "Composite", "Mask", "Utility",
            "Output"} <= categories
    # every addable kind runs with its defaults, and produces every output it declares
    context = EvalContext(8, 6)
    source = _pixels(size=(6, 8))
    for kind in ADDABLE_KINDS:
        inputs = {}
        for spec in kind.inputs:
            if spec.type is SocketType.IMAGE:
                inputs[spec.key] = image_value(source)
            elif spec.type is SocketType.MASK:
                inputs[spec.key] = mask_value(source[..., 0])
            elif spec.type is SocketType.VECTOR:
                inputs[spec.key] = vector_value(np.zeros((6, 8, 2), np.float32))
            else:
                inputs[spec.key] = scalar_value(source[..., 0])
        outputs = process_node(kind.key, inputs, default_params(kind.key), context)
        for spec in kind.outputs:
            assert spec.key in outputs, f"{kind.key} did not produce {spec.key}"


def test_node_kinds_declare_unique_socket_keys_and_valid_parameter_defaults():
    for kind in NODE_KINDS.values():
        input_keys = [spec.key for spec in kind.inputs]
        output_keys = [spec.key for spec in kind.outputs]
        assert len(input_keys) == len(set(input_keys)), kind.key
        assert len(output_keys) == len(set(output_keys)), kind.key
        for spec in kind.params:
            assert spec.clamp(default_params(kind.key)[spec.name]) == pytest.approx(spec.default) \
                if spec.numeric() else spec.clamp(spec.default) == spec.default
        for spec in kind.inputs + kind.outputs:
            assert spec.type in tuple(SocketType)


def test_a_file_parameter_is_declared_as_a_picker_not_plain_text():
    assert NODE_KINDS["read_image"].params[0].kind == "file"


def test_only_single_image_in_and_out_nodes_splice_into_a_wire():
    assert NODE_KINDS["blur"].splices_into_a_wire
    assert not NODE_KINDS["mix"].splices_into_a_wire            # two image inputs
    assert not NODE_KINDS["separate_rgba"].splices_into_a_wire  # four outputs
    assert not NODE_KINDS["input"].splices_into_a_wire
    assert not NODE_KINDS["viewer"].splices_into_a_wire
    assert not NODE_KINDS["mask_blur"].splices_into_a_wire      # mask in, mask out


# --- typed links ----------------------------------------------------------------------------------------------
def test_safe_conversions_are_allowed_and_lossy_ones_are_not():
    assert sockets_compatible(SocketType.IMAGE, SocketType.IMAGE)
    assert sockets_compatible(SocketType.IMAGE, SocketType.MASK)
    assert sockets_compatible(SocketType.IMAGE, SocketType.SCALAR)
    assert sockets_compatible(SocketType.VECTOR, SocketType.DEPTH)
    assert sockets_compatible(SocketType.SCALAR, SocketType.IMAGE)
    assert not sockets_compatible(SocketType.MASK, SocketType.VECTOR)
    assert not sockets_compatible(SocketType.DEPTH, SocketType.VECTOR)
    assert not sockets_compatible(SocketType.IMAGE, SocketType.COLOR)


def test_connecting_two_image_sockets_works_and_incompatible_pairs_are_refused():
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    separate = graph.add_node("separate_rgba", 100, 300)
    graph.connect(input_node.id, separate.id)
    depth = graph.add_node("matte_from_depth", 300, 300)
    graph.connect(separate.id, depth.id, "r", "depth")          # value → depth is a safe widening
    assert graph.source_of(depth.id, "depth") == separate.id
    displace = graph.add_node("displace", 300, 500)
    with pytest.raises(ValueError, match="cannot connect"):
        graph.connect(separate.id, displace.id, "a", "vector")  # a matte cannot become a vector field


def test_a_multi_input_node_keeps_one_link_per_socket():
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    mix = graph.add_node("mix", 200, 200)
    assert graph.connect(input_node.id, mix.id, "output", "fg")
    assert graph.connect(input_node.id, mix.id, "output", "bg")
    assert len(graph.incoming_links(mix.id)) == 2
    # reconnecting the foreground replaces only the foreground
    other = graph.add_node("color", 100, 400)
    assert graph.connect(other.id, mix.id, "output", "fg")
    links = graph.incoming_links(mix.id)
    assert links["fg"].source == other.id and links["bg"].source == input_node.id


def test_disconnecting_one_socket_leaves_the_other_inputs_alone():
    graph = CompositorGraph.default()
    mix = graph.add_node("mix", 200, 200)
    graph.connect(graph.input_node().id, mix.id, "output", "fg")
    graph.connect(graph.input_node().id, mix.id, "output", "bg")
    assert graph.disconnect(mix.id, "fg")
    assert set(graph.incoming_links(mix.id)) == {"bg"}
    assert graph.disconnect(mix.id)                              # no socket: every input
    assert graph.incoming_links(mix.id) == {}


def test_the_legacy_node_level_api_defaults_to_the_first_socket():
    graph = CompositorGraph.default()
    gamma = graph.add_node("gamma", 120, 40)
    graph.connect(graph.input_node().id, gamma.id)
    link = graph.incoming(gamma.id)
    assert link.target_socket == "input" and link.source_socket == "output"
    assert graph.source_of(gamma.id) == graph.input_node().id


# --- evaluation -----------------------------------------------------------------------------------------------
def test_a_two_input_mix_blends_its_sockets():
    graph = CompositorGraph.default()
    fg = graph.add_node("color", 100, 300, {"color": "#ffffff"})
    mix = graph.add_node("mix", 300, 200, {"blend": "Over", "factor": 1.0})
    viewer = graph.viewer_node()
    graph.connect(fg.id, mix.id, "output", "fg")
    graph.connect(graph.input_node().id, mix.id, "output", "bg")
    graph.connect(mix.id, viewer.id)
    out = evaluate(graph, _pixels(0.0))
    assert out is not None and out[0, 0, :3] == pytest.approx([1.0, 1.0, 1.0])


def test_a_split_node_feeds_two_downstream_branches_from_one_evaluation():
    graph = CompositorGraph.default()
    separate = graph.add_node("separate_rgba", 100, 300)
    graph.connect(graph.input_node().id, separate.id)
    red = graph.add_node("math", 300, 200, {"operation": "Multiply", "value": 2.0})
    graph.connect(separate.id, red.id, "r", "input")
    combine = graph.add_node("combine_rgb", 500, 300)
    graph.connect(separate.id, combine.id, "r", "r")            # green / blue stay at their defaults
    graph.connect(combine.id, graph.viewer_node().id)
    out = evaluate(graph, _pixels(0.25))
    assert out is not None and out[0, 0, :3] == pytest.approx([0.25, 0.0, 0.0])
    assert evaluate(graph, _pixels(0.25))[0, 0, 3] == pytest.approx(1.0)


def test_every_output_node_is_evaluated_and_the_primary_one_is_returned_by_evaluate():
    graph = CompositorGraph.default()
    primary = graph.viewer_node()
    secondary = graph.add_node("viewer", 700, 400)
    exposure = graph.add_node("exposure", 200, 200, {"gain": 2.0})
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, primary.id)
    graph.connect(graph.input_node().id, secondary.id)
    images = evaluate_all(graph, _pixels(0.25))
    assert set(images) == {primary.id, secondary.id}
    assert images[primary.id][0, 0, 0] == pytest.approx(0.5)
    assert images[secondary.id][0, 0, 0] == pytest.approx(0.25)
    assert evaluate(graph, _pixels(0.25))[0, 0, 0] == pytest.approx(0.5)


def test_a_shared_upstream_node_is_computed_once_for_every_viewer(monkeypatch):
    from importlib import import_module
    evaluate_module = import_module("fractalchemy.compositor.evaluate")
    calls = []
    real = evaluate_module.process_node

    def counting(kind, inputs, params, context):
        calls.append(kind)
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", counting)
    graph = CompositorGraph.default()
    extra = graph.add_node("viewer", 700, 400)
    blur = graph.add_node("blur", 120, 300)
    exposure = graph.add_node("exposure", 320, 200)
    gamma = graph.add_node("gamma", 320, 400)
    graph.connect(graph.input_node().id, blur.id)
    graph.connect(blur.id, exposure.id)
    graph.connect(blur.id, gamma.id)
    graph.connect(exposure.id, graph.viewer_node().id)
    graph.connect(gamma.id, extra.id)
    evaluate_all(graph, _pixels(0.25))
    assert calls.count("blur") == 1                       # one evaluation, two viewers


def test_an_unwired_viewer_evaluates_to_none_while_the_others_still_render():
    graph = CompositorGraph.default()
    empty = graph.add_node("viewer", 700, 400)
    images = evaluate_all(graph, _pixels(0.5))
    assert images[empty.id] is None
    assert images[graph.viewer_node().id] is not None


def test_generators_use_the_project_resolution_not_the_source_pixels():
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    checker = graph.add_node("checker", 200, 0, {"size": 4})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(checker.id, viewer.id)
    out = evaluate(graph, _pixels(0.0, size=(64, 48)))
    assert out is not None and out.shape == (48, 64, 4)
    assert len(np.unique(out[..., 0])) == 2                       # a two-tone checker, not a blank frame


def test_read_image_node_is_optional_and_degrades_to_transparent(tmp_path):
    # WP4-2 / WP8-3 ledger: a missing Read Image file now records one structured `read_image`
    # diagnostic (node id, resolved path, reason) while the node still degrades to transparent
    # zeros at the context domain under isolated evaluation.
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    missing = str(tmp_path / "missing.png")
    read = graph.add_node("read_image", 200, 0, {"path": missing})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(read.id, viewer.id)
    diagnostics: list[EvaluationDiagnostic] = []
    evaluator = GraphEvaluator(graph, _pixels(0.0), isolate=True, diagnostics=diagnostics)
    out = evaluator.viewer_image(viewer.id)
    assert out is not None and out.shape == (12, 16, 4) and float(out[..., 3].max()) == 0.0
    assert len(diagnostics) == 1
    entry = diagnostics[0]
    assert entry.kind == "read_image" and entry.node_id == read.id and entry.title == "Read Image"
    assert str(Path(missing).resolve()) in entry.message and "not found" in entry.message
    assert entry.severity == "error" and entry.fatal


# --- WP4-2: Read Image path resolution and load diagnostics -----------------------------------------------------
def _write_png8(path: Path, rgba: tuple[int, int, int, int], size: tuple[int, int] = (6, 4)) -> Path:
    """A PNG filled with one exact RGBA byte value; `size` is (width, height)."""
    width, height = size
    Image.fromarray(np.tile(np.array(rgba, dtype=np.uint8), (height, width, 1)), "RGBA").save(path)
    return path


def _read_image_graph(path_param: str, with_invert_branch: bool = False):
    """An input → Read Image → Output graph, optionally with a second input → invert → Output branch."""
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    read = graph.add_node("read_image", 200, 0, {"path": path_param})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(read.id, viewer.id)
    other = None
    if with_invert_branch:
        invert = graph.add_node("invert", 200, 220)
        other = graph.add_node("viewer", 400, 220)
        graph.connect(graph.input_node().id, invert.id)
        graph.connect(invert.id, other.id)
    return graph, read, viewer, other


def test_read_image_relative_path_resolves_against_source_directory(tmp_path):
    ref = tmp_path / "ref"
    (ref / "sub").mkdir(parents=True)
    source = _write_png8(ref / "source.png", (200, 100, 50, 255))
    second = _write_png8(ref / "sub" / "second.png", (10, 20, 30, 255))
    expected = load_image(second).pixels

    graph, read, _viewer, _other = _read_image_graph("sub/second.png")
    out = evaluate(graph, _pixels(0.0, size=(6, 4)), str(source))
    assert out is not None and out.shape == (4, 6, 4)
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
    assert read.params["path"] == "sub/second.png"                    # the stored param is never rewritten

    graph, _read, _viewer, _other = _read_image_graph(str(second))    # an absolute path loads the same file
    absolute = evaluate(graph, _pixels(0.0, size=(6, 4)), str(source))
    assert absolute is not None
    np.testing.assert_allclose(absolute, expected, rtol=1e-5, atol=1e-6)


def test_read_image_tilde_and_empty_path_behavior(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    own = _write_png8(tmp_path / "img.png", (5, 200, 90, 255))
    ref = tmp_path / "ref"
    ref.mkdir()
    _write_png8(ref / "from_source.png", (250, 5, 5, 255))
    source = _write_png8(ref / "source.png", (0, 0, 0, 255))
    expected = load_image(own).pixels

    calls: list[str] = []
    real_load = compositor_images.load_image

    def spy(requested):
        calls.append(str(requested))
        return real_load(requested)

    monkeypatch.setattr(compositor_images, "load_image", spy)

    # "~/img.png" expands against HOME even with a source loaded.
    tilde = {"path": "~/img.png"}
    out = process_node("read_image", {}, tilde, EvalContext(6, 4, source_path=str(source)))["output"].array
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
    assert tilde["path"] == "~/img.png"                               # stored param untouched

    # A relative path resolves against the source directory, not the working directory.
    from_source = {"path": "from_source.png"}
    out = process_node("read_image", {}, from_source, EvalContext(6, 4, source_path=str(source)))["output"].array
    np.testing.assert_allclose(out, load_image(ref / "from_source.png").pixels, rtol=1e-5, atol=1e-6)
    assert from_source["path"] == "from_source.png"

    # With no source, a relative path resolves against the working directory.
    from_cwd = {"path": "img.png"}
    out = process_node("read_image", {}, from_cwd, EvalContext(6, 4))["output"].array
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
    assert from_cwd["path"] == "img.png"
    assert calls == [str(Path("~/img.png").expanduser().resolve()), str((ref / "from_source.png").resolve()),
                     str((tmp_path / "img.png").resolve())]

    # An empty path is transparent with no diagnostic of any severity and no file access at all.
    empty = {"path": ""}
    collected: list[EvaluationDiagnostic] = []
    context = EvalContext(6, 4, on_diagnostic=collected.append)
    out = process_node("read_image", {}, empty, context)["output"].array
    assert out.shape == (4, 6, 4) and not out.any()
    assert context.diagnostics in (None, []) and collected == []
    assert len(calls) == 3
    assert empty["path"] == ""


def test_read_image_missing_corrupt_and_unreadable_files_record_diagnostics(tmp_path, monkeypatch):
    ref = tmp_path / "ref"
    ref.mkdir()
    source = ref / "source.png"
    _write_png8(source, (10, 20, 30, 255))
    source_pixels = _pixels(0.25, size=(6, 4))

    def isolated(path_param: str):
        graph, read, viewer, other = _read_image_graph(path_param, with_invert_branch=True)
        diagnostics: list[EvaluationDiagnostic] = []
        evaluator = GraphEvaluator(graph, source_pixels, str(source), isolate=True, diagnostics=diagnostics)
        return evaluator, diagnostics, read.id, viewer.id, other.id

    # A missing relative path: one diagnostic naming node / resolved path / reason, transparent
    # output, and the other viewer branch still renders.
    evaluator, diagnostics, read_id, viewer_id, other_id = isolated("missing.png")
    out = evaluator.viewer_image(viewer_id)
    assert out is not None and out.shape == (4, 6, 4) and float(out[..., 3].max()) == 0.0
    other = evaluator.viewer_image(other_id)
    assert other is not None and other.shape == (4, 6, 4)
    np.testing.assert_allclose(other[..., :3], 0.75, rtol=1e-5, atol=1e-6)   # invert of the 0.25 input
    assert len(diagnostics) == 1
    entry = diagnostics[0]
    resolved = str((ref / "missing.png").resolve())
    assert entry.kind == "read_image" and entry.node_id == read_id and entry.title == "Read Image"
    assert resolved in entry.message and "not found" in entry.message
    assert entry.severity == "error" and entry.fatal
    assert resolved not in evaluator.context.image_cache()             # no negative caching

    # Corrupt bytes: the diagnostic names the path and keeps the decoder error; strict evaluation
    # raises EvaluationError with the same detail.
    corrupt = _write_png8(ref / "corrupt.png", (1, 2, 3, 255))
    corrupt.write_bytes(b"not a png")
    evaluator, diagnostics, read_id, viewer_id, _other_id = isolated("corrupt.png")
    out = evaluator.viewer_image(viewer_id)
    assert out is not None and float(out[..., 3].max()) == 0.0
    assert len(diagnostics) == 1
    entry = diagnostics[0]
    assert str(corrupt.resolve()) in entry.message and entry.kind == "read_image"
    assert "ImageLoadError" in entry.detail
    graph, _read, _viewer, _other = _read_image_graph("corrupt.png")
    with pytest.raises(EvaluationError) as excinfo:
        evaluate(graph, source_pixels, str(source))
    assert excinfo.value.diagnostic.kind == "read_image"
    assert excinfo.value.diagnostic.detail == entry.detail

    # A directory path: named in the diagnostic, no crash.
    directory = ref / "directory"
    directory.mkdir()
    evaluator, diagnostics, _read_id, viewer_id, _other_id = isolated(str(directory))
    out = evaluator.viewer_image(viewer_id)
    assert out is not None and float(out[..., 3].max()) == 0.0
    assert len(diagnostics) == 1
    assert str(directory.resolve()) in diagnostics[0].message and diagnostics[0].kind == "read_image"

    # An unreadable file: same contract (skipped where permissions are not enforced).
    locked = _write_png8(ref / "locked.png", (1, 2, 3, 255))
    locked.chmod(0o000)
    try:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            pytest.skip("root ignores file permissions")
        if os.access(locked, os.R_OK):
            pytest.skip("file permissions are not enforced in this environment")
        evaluator, diagnostics, _read_id, viewer_id, _other_id = isolated("locked.png")
        out = evaluator.viewer_image(viewer_id)
        assert out is not None and float(out[..., 3].max()) == 0.0
        assert len(diagnostics) == 1
        assert str(locked.resolve()) in diagnostics[0].message
        assert "Permission denied" in diagnostics[0].detail
    finally:
        locked.chmod(0o644)

    # A decoder that returns an invalid / empty raster: one diagnostic, no silent (1, 1, 4) result,
    # and the output stays at the context domain.
    class _BadImage:
        pixels = np.zeros((1, 1, 3), np.float32)

    monkeypatch.setattr(compositor_images, "load_image", lambda _requested: _BadImage())
    evaluator, diagnostics, _read_id, viewer_id, _other_id = isolated("anything.png")
    out = evaluator.viewer_image(viewer_id)
    assert out is not None and out.shape == (4, 6, 4) and float(out[..., 3].max()) == 0.0
    assert len(diagnostics) == 1
    assert str((ref / "anything.png").resolve()) in diagnostics[0].message
    assert "unexpected shape" in diagnostics[0].message and diagnostics[0].kind == "read_image"


def test_missing_read_image_file_created_later_is_not_negatively_cached(tmp_path):
    ref = tmp_path / "ref"
    ref.mkdir()
    source = _write_png8(ref / "source.png", (10, 20, 30, 255))
    target = ref / "later.png"
    source_pixels = _pixels(0.25, size=(6, 4))

    def evaluate_once() -> tuple[GraphEvaluator, list[EvaluationDiagnostic], np.ndarray]:
        graph, _read, viewer, _other = _read_image_graph("later.png")
        diagnostics: list[EvaluationDiagnostic] = []
        evaluator = GraphEvaluator(graph, source_pixels, str(source), isolate=True, diagnostics=diagnostics)
        out = evaluator.viewer_image(viewer.id)
        return evaluator, diagnostics, out

    evaluator, diagnostics, out = evaluate_once()
    assert out is not None and float(out[..., 3].max()) == 0.0
    assert len(diagnostics) == 1
    assert str(target.resolve()) not in evaluator.context.image_cache()

    _write_png8(target, (90, 200, 10, 255))                            # the file appears after the failure
    evaluator, diagnostics, out = evaluate_once()
    assert diagnostics == []
    np.testing.assert_allclose(out, load_image(target).pixels, rtol=1e-5, atol=1e-6)


def test_read_image_valid_behaviour_preserved_context_dims(tmp_path, monkeypatch):
    ref = tmp_path / "ref"
    ref.mkdir()
    source = _write_png8(ref / "source.png", (0, 0, 0, 255))
    picked = _write_png8(ref / "picked.png", (20, 80, 240, 255))
    expected = load_image(picked).pixels

    calls: list[str] = []
    real_load = compositor_images.load_image

    def spy(requested):
        calls.append(str(requested))
        return real_load(requested)

    monkeypatch.setattr(compositor_images, "load_image", spy)

    # One graph, two Read Image nodes (one relative, one absolute) that resolve to the same file.
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    relative = graph.add_node("read_image", 200, 0, {"path": "picked.png"})
    absolute = graph.add_node("read_image", 200, 200, {"path": str(picked)})
    first_viewer = graph.add_node("viewer", 400, 0)
    second_viewer = graph.add_node("viewer", 400, 200)
    graph.connect(relative.id, first_viewer.id)
    graph.connect(absolute.id, second_viewer.id)

    results = evaluate_all(graph, _pixels(0.0, size=(6, 4)), str(source))
    assert len(calls) == 1                                             # one load per resolved path per job
    for image in results.values():
        assert image is not None and image.shape == (4, 6, 4)
        np.testing.assert_allclose(image, expected, rtol=1e-5, atol=1e-6)
        assert float(image[..., 3].min()) == 1.0                       # opaque: no hidden-RGB fringe

    # A fresh job (new context / cache) reads the file again.
    evaluate_all(graph, _pixels(0.0, size=(6, 4)), str(source))
    assert len(calls) == 2


def test_a_cycle_is_still_refused_with_typed_sockets():
    graph = CompositorGraph.default()
    first = graph.add_node("mix", 100, 100)
    second = graph.add_node("mix", 300, 100)
    graph.connect(first.id, second.id, "output", "fg")
    with pytest.raises(ValueError, match="cycle"):
        graph.connect(second.id, first.id, "output", "bg")


# --- validation -----------------------------------------------------------------------------------------------
def test_validation_allows_several_outputs_but_requires_each_to_be_wired():
    graph = CompositorGraph.default()
    extra = graph.add_node("viewer", 700, 400)
    assert any("no input" in problem for problem in graph.validate())
    graph.connect(graph.input_node().id, extra.id)
    assert graph.validate() == []
    graph.remove_node(extra.id)
    assert graph.validate() == []


def test_the_last_output_node_cannot_be_removed_but_extra_ones_can():
    graph = CompositorGraph.default()
    extra = graph.add_node("viewer", 700, 400)
    assert graph.remove_node(extra.id)
    with pytest.raises(ValueError):
        graph.remove_node(graph.viewer_node().id)


def test_a_required_multi_input_is_reported_when_missing():
    graph = CompositorGraph.default()
    mix = graph.add_node("mix", 200, 200)
    graph.connect(mix.id, graph.viewer_node().id)
    assert any("Mix node has no input" in problem for problem in graph.validate())
    graph.connect(graph.input_node().id, mix.id, "output", "fg")
    graph.connect(graph.input_node().id, mix.id, "output", "bg")
    assert graph.validate() == []


# --- WP5-3: parameter-aware switch required inputs and validation ----------------------------------------------
def test_required_inputs_matrix_for_switch_and_regular_nodes():
    assert required_inputs is nodes_required_inputs
    for kind in ("switch", "switch_data"):
        assert required_inputs(kind) == ("input1",)
        assert required_inputs(kind, {}) == ("input1",)
        assert required_inputs(kind, {"index": 1}) == ("input1",)
        assert required_inputs(kind, {"index": 2}) == ("input2",)
        assert required_inputs(kind, {"index": 4}) == ("input4",)
        assert required_inputs(kind, {"index": 0}) == ("input1",)
        assert required_inputs(kind, {"index": -2}) == ("input1",)
        assert required_inputs(kind, {"index": 5}) == ("input4",)
        assert required_inputs(kind, {"index": 99}) == ("input4",)
    assert required_inputs("combine_rgba") == ()
    assert required_inputs("mix") == ("fg", "bg")
    assert required_inputs("porter_duff") == ("fg", "bg")
    assert required_inputs("exposure") == ("input",)
    assert required_inputs("z_combine") == ("image_a", "depth_a", "image_b", "depth_b")
    luma_spec = NODE_KINDS["luma_key"]
    assert required_inputs("luma_key") == tuple(spec.key for spec in luma_spec.inputs if spec.required)
    assert required_inputs("luma_key") == ("input",)
    with pytest.raises(KeyError):
        required_inputs("no-such-kind")


def test_validation_accepts_unselected_unwired_switch_sockets_and_reports_selected():
    graph = CompositorGraph()
    input_node = graph.add_node("input", 0, 0)
    switch = graph.add_node("switch", 200, 0, {"index": 2})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(input_node.id, switch.id, "output", "input2")
    graph.connect(switch.id, viewer.id)
    assert graph.validate() == []

    assert graph.set_param(switch.id, "index", 1)
    problems = graph.validate()
    assert len(problems) == 1
    assert "input1" in problems[0]
    assert switch.title in problems[0] or switch.id in problems[0]
    assert graph.set_param(switch.id, "index", 3)
    problems = graph.validate()
    assert len(problems) == 1
    assert "input3" in problems[0]
    assert switch.title in problems[0] or switch.id in problems[0]
    for key in ("input1", "input3", "input4"):
        graph.connect(input_node.id, switch.id, "output", key)
    assert graph.validate() == []

    data_graph = CompositorGraph()
    data_graph.add_node("input", 0, 0)
    value = data_graph.add_node("value", 0, 100, {"value": 0.25})
    switch_data = data_graph.add_node("switch_data", 200, 100, {"index": 2})
    ramp = data_graph.add_node("color_ramp", 400, 100)
    data_viewer = data_graph.add_node("viewer", 600, 100)
    data_graph.connect(value.id, switch_data.id, "output", "input2")
    data_graph.connect(switch_data.id, ramp.id)
    data_graph.connect(ramp.id, data_viewer.id)
    assert data_graph.validate() == []

    assert data_graph.set_param(switch_data.id, "index", 1)
    problems = data_graph.validate()
    assert len(problems) == 1
    assert "input1" in problems[0]
    assert switch_data.title in problems[0] or switch_data.id in problems[0]
    assert data_graph.set_param(switch_data.id, "index", 3)
    problems = data_graph.validate()
    assert len(problems) == 1
    assert "input3" in problems[0]
    assert switch_data.title in problems[0] or switch_data.id in problems[0]
    for key in ("input1", "input3", "input4"):
        data_graph.connect(value.id, switch_data.id, "output", key)
    assert data_graph.validate() == []


# --- serialisation --------------------------------------------------------------------------------------------
def test_serialisation_keeps_every_socket_and_round_trips():
    graph = CompositorGraph.default()
    graph.title = "Typed graph"
    exposure = graph.add_node("exposure", 200, 200, {"gain": 1.5})
    exposure.title_override = "Grade"
    exposure.muted = True
    mix = graph.add_node("mix", 300, 200)
    graph.connect(graph.input_node().id, mix.id, "output", "fg")
    graph.connect(graph.input_node().id, mix.id, "output", "bg")
    data = graph.to_dict()
    assert data["version"] == 3
    assert set(data) == {"version", "counter", "title", "nodes", "links"}
    assert data["title"] == "Typed graph"
    assert all(set(entry) == {"id", "kind", "x", "y", "params", "title", "muted"}
               for entry in data["nodes"])
    assert all("source_socket" in link and "target_socket" in link for link in data["links"])
    assert CompositorGraph.from_dict(data).to_dict() == data


def test_a_version_one_graph_migrates_onto_the_primary_image_sockets():
    legacy = {
        "version": 1,
        "counter": 3,
        "nodes": [{"id": "input-1", "kind": "input", "x": 0, "y": 0, "params": {}},
                  {"id": "gamma-2", "kind": "gamma", "x": 100, "y": 0, "params": {"exponent": 2.2}},
                  {"id": "viewer-3", "kind": "viewer", "x": 300, "y": 0, "params": {}}],
        "links": [{"source": "input-1", "target": "gamma-2"}, {"source": "gamma-2", "target": "viewer-3"}],
    }
    graph = CompositorGraph.from_dict(legacy)
    assert [link.source_socket for link in graph.links] == ["output", "output"]
    assert [link.target_socket for link in graph.links] == ["input", "input"]
    assert graph.validate() == []


def test_a_version_one_graph_with_a_multi_input_node_still_lands_somewhere_sensible():
    legacy = {"version": 1, "nodes": [
        {"id": "input-1", "kind": "input", "params": {}},
        {"id": "mix-2", "kind": "mix", "params": {}},
        {"id": "viewer-3", "kind": "viewer", "params": {}}],
        "links": [{"source": "input-1", "target": "mix-2"}, {"source": "mix-2", "target": "viewer-3"}]}
    graph = CompositorGraph.from_dict(legacy)
    assert graph.source_of("mix-2", "fg") == "input-1"           # the first input socket
    assert any("no input" in problem for problem in graph.validate())   # the background is still missing


def test_saved_v1_v2_graph_frame_key_is_offset():
    # WP4-4: the stored "frame" parameter survives every graph version as an offset — never rewritten.
    for version in (1, 2, 3):
        sockets = {"source_socket": "output", "target_socket": "input"} if version >= 2 else {}
        data = {"version": version,
                "nodes": [{"id": "t1", "kind": "time", "x": 40.0, "y": 100.0, "params": {"frame": 7},
                           "title": "Frame 7", "extra": "tolerated"},
                          {"id": "v1", "kind": "viewer", "x": 240.0, "y": 100.0, "params": {}}],
                "links": [{"source": "t1", "target": "v1", **sockets}]}
        graph = CompositorGraph.from_dict(data)
        node = graph.nodes["t1"]
        assert node.params["frame"] == 7                          # preserved as an offset, not remapped
        assert node.title_override == "Frame 7"                   # titles and unknown extra fields are tolerated
        assert graph.to_dict()["nodes"][0]["params"] == {"frame": 7}   # serialisation round-trips the key unchanged
        emitted = evaluate_all(graph, np.zeros((6, 8, 4), dtype=np.float32), frame=3)
        image = emitted["v1"]
        assert image is not None and image.shape == (6, 8, 4)     # evaluation frame 3 + offset 7 = 10
        np.testing.assert_array_equal(image[..., 0], np.full((6, 8), 10.0, dtype=np.float32))


# --- recipe ---------------------------------------------------------------------------------------------------
def test_the_recipe_formats_non_numeric_parameters_readably():
    graph = CompositorGraph.default()
    mix = graph.add_node("mix", 100, 100, {"blend": "Screen", "factor": 0.5})
    graph.connect(graph.input_node().id, mix.id, "output", "fg")
    graph.connect(graph.input_node().id, mix.id, "output", "bg")
    graph.connect(mix.id, graph.viewer_node().id)
    text = recipe(graph, "shot.exr")
    assert "Mix" in text and "blend=Screen" in text and "factor=0.5" in text


def test_the_recipe_notes_extra_viewers():
    graph = CompositorGraph.default()
    graph.add_node("viewer", 700, 400)
    assert "viewers: 2" in recipe(graph)


def test_a_node_parameter_can_be_a_bool_enum_colour_or_text():
    graph = CompositorGraph.default()
    node = graph.add_node("luma_key", 100, 100)
    assert graph.set_param(node.id, "low", 0.4)
    graph.add_node("alpha_from_luma", 100, 200)
    shape = graph.add_node("shape", 100, 300)
    assert graph.set_param(shape.id, "shape", "Ellipse")
    assert graph.nodes[shape.id].params["shape"] == "Ellipse"
    assert not graph.set_param(shape.id, "shape", "Triangle")     # not a choice → refused, not stored
    assert graph.nodes[shape.id].params["shape"] == "Ellipse"
    assert graph.set_param(shape.id, "color", "#112233")
    assert graph.nodes[shape.id].params["color"] == "#112233"
    assert not graph.set_param(shape.id, "color", "not-a-colour")  # unparsable → refused, not reset
    assert graph.nodes[shape.id].params["color"] == "#112233"


def test_the_graph_alias_stays_importable():
    assert GraphAlias is CompositorGraph
    assert Link("a", "b").target_socket == "input"


# --- WP5-4: GraphNode.muted, document history, spliceability and serialisation --------------------------------
def test_graph_node_muted_default_copy_and_serialisation():
    import fractalchemy.compositor as compositor_package
    import fractalchemy.compositor.nodes as nodes_package

    assert compositor_package.is_spliceable is nodes_package.is_spliceable
    assert "is_spliceable" in compositor_package.__all__
    assert "is_spliceable" in nodes_package.__all__

    node = GraphNode("exposure-2", "exposure", 10.0, 20.0, {"gain": 2.0}, "Custom exposure")
    assert node.muted is False
    data = node.to_dict()
    assert set(data) == {"id", "kind", "x", "y", "params", "title", "muted"}
    assert data["muted"] is False
    assert data["title"] == "Custom exposure"
    assert GraphNode.from_dict(data).muted is False
    assert GraphNode.from_dict(data).to_dict() == data

    node.muted = True
    data = node.to_dict()
    assert data["muted"] is True
    copied = node.copy()
    assert copied is not node and copied.muted is True
    assert copied.params == node.params and copied.params is not node.params
    copied.params["gain"] = 99.0
    assert node.params["gain"] == 2.0
    assert GraphNode.from_dict(data).muted is True
    assert GraphNode.from_dict({**data, "muted": False}).muted is False
    assert GraphNode.from_dict({**data, "muted": False, "future_field": {"tolerated": True}}).muted is False
    assert GraphNode.from_dict({k: v for k, v in data.items() if k != "muted"}).muted is False
    assert GraphNode.from_dict({**data, "unknown_metadata": [1, 2, 3]}).muted is True

    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 200, 100, {"gain": 2.0})
    exposure.muted = True
    serialised = graph.to_dict()
    assert serialised["version"] == 3
    by_id = {entry["id"]: entry for entry in serialised["nodes"]}
    assert by_id[exposure.id]["muted"] is True
    assert by_id[graph.input_node().id]["muted"] is False
    assert by_id[graph.viewer_node().id]["muted"] is False
    graph_copy = graph.copy()
    assert graph_copy is not graph
    assert graph_copy.nodes[exposure.id].muted is True
    graph_copy.nodes[exposure.id].muted = False
    assert graph.nodes[exposure.id].muted is True
    loaded = CompositorGraph.from_dict(serialised)
    assert loaded.nodes[exposure.id].muted is True
    assert loaded.to_dict() == serialised
    assert CompositorGraph.default().to_dict()["version"] == 3
    assert all(entry["muted"] is False for entry in CompositorGraph.default().to_dict()["nodes"])


def test_document_set_muted_toggle_undo_redo_noop_and_protected():
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 200, 100, {"gain": 2.0})
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, graph.viewer_node().id)
    document = CompositorDocument(graph)
    notifications: list[int] = []
    document.add_listener(lambda: notifications.append(1))

    assert document.set_muted(exposure.id, True) is True
    assert document.graph.nodes[exposure.id].muted is True
    assert document.can_undo is True and len(notifications) == 1
    undo_depth = len(document._undo)

    # Setting the same state again is a silent no-op (no history, no listener).
    assert document.set_muted(exposure.id, True) is False
    assert document.set_muted(exposure.id, 1) is False
    assert len(document._undo) == undo_depth and len(notifications) == 1
    assert document.can_redo is False

    assert document.undo() is True
    assert document.graph.nodes[exposure.id].muted is False
    assert len(notifications) == 2
    assert document.redo() is True
    assert document.graph.nodes[exposure.id].muted is True
    assert len(notifications) == 3

    assert document.toggle_muted(exposure.id) is False
    assert document.graph.nodes[exposure.id].muted is False
    assert len(notifications) == 4 and len(document._undo) == 2
    assert document.toggle_muted(exposure.id) is True
    assert document.graph.nodes[exposure.id].muted is True
    assert len(notifications) == 5 and len(document._undo) == 3

    # Protected and unknown ids never mute, record history or notify.
    history_before = len(document._undo)
    for protected in (graph.input_node().id, graph.viewer_node().id, "no-such-node"):
        assert document.set_muted(protected, True) is False
        assert document.toggle_muted(protected) is False
    assert len(notifications) == 5 and len(document._undo) == history_before
    assert document.graph.input_node().muted is False
    assert document.graph.viewer_node().muted is False

    # Copying and replacing the graph preserve the muted state (and replacement is undoable).
    copied = document.graph.copy()
    assert copied.nodes[exposure.id].muted is True
    replacement = CompositorGraph.default()
    replacement_exposure = replacement.add_node("exposure", 200, 100, {"gain": 3.0})
    replacement.connect(replacement.input_node().id, replacement_exposure.id)
    replacement.connect(replacement_exposure.id, replacement.viewer_node().id)
    replacement_exposure.muted = True
    assert document.replace_graph(replacement) is True
    assert document.graph.nodes[replacement_exposure.id].muted is True
    assert document.undo() is True
    assert document.graph.nodes[exposure.id].muted is True
    document.set_graph(copied)
    assert document.graph.nodes[exposure.id].muted is True
    assert not document.can_undo and not document.can_redo


def test_is_spliceable_predicate_matches_specs_for_every_kind():
    assert is_spliceable is nodes_is_spliceable
    for kind, spec in NODE_KINDS.items():
        expected = (kind not in {"input", "viewer"} and len(spec.inputs) == 1 and len(spec.outputs) == 1
                    and spec.inputs[0].type is SocketType.IMAGE and spec.outputs[0].type is SocketType.IMAGE)
        assert is_spliceable(kind) is expected, kind
    assert is_spliceable("not-a-node-kind") is False
    for kind in ("exposure", "blur", "premultiply", "invert", "gamma", "crop", "resize"):
        assert is_spliceable(kind) is True, kind
    for kind in ("input", "viewer", "gradient", "mix", "porter_duff", "luma_key", "noise", "separate_rgba",
                 "time", "mask_blur", "combine_rgba", "value"):
        assert is_spliceable(kind) is False, kind



# --- WP6-1: schema v3, tolerant/strict readers and metadata preservation ----------------------------------------
def _wp61_valid_graph_data() -> dict:
    graph = CompositorGraph.default()
    graph.title = "Strict fixture"
    exposure = graph.add_node("exposure", 120.5, 40.25, {"gain": 1.75})
    exposure.title_override = "Grade"
    exposure.muted = True
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, graph.viewer_node().id)
    data = graph.to_dict()
    return copy.deepcopy(data)


def test_schema_v3_exact_shape_keys_and_full_roundtrip():
    data = _wp61_valid_graph_data()
    assert set(data) == {"version", "counter", "title", "nodes", "links"}
    assert data["version"] == 3 and type(data["counter"]) is int
    assert data["title"] == "Strict fixture"
    for entry in data["nodes"]:
        assert set(entry) == {"id", "kind", "x", "y", "params", "title", "muted"}
        assert isinstance(entry["muted"], bool)
        assert isinstance(entry["title"], str)
        assert "title_override" not in entry
    for link in data["links"]:
        assert set(link) == {"source", "target", "source_socket", "target_socket"}

    loaded = CompositorGraph.from_dict(data)
    assert loaded.title == "Strict fixture"
    assert loaded._counter == data["counter"]
    assert loaded.links == CompositorGraph.from_dict(data).links
    for entry in data["nodes"]:
        node = loaded.nodes[entry["id"]]
        assert node.kind == entry["kind"]
        assert node.x == entry["x"] and node.y == entry["y"]
        assert node.params == entry["params"] and node.params is not entry["params"]
        assert node.title_override == entry["title"]
        assert node.muted is entry["muted"]
    assert loaded.to_dict() == data
    assert CompositorGraph.from_dict(data).to_dict() == data
    assert CompositorGraph.from_dict(data).copy().to_dict() == data


def test_graph_title_api_copy_replace_and_default_empty():
    assert CompositorGraph().title == ""
    assert CompositorGraph.default().title == ""
    assert CompositorGraph.default().to_dict()["title"] == ""
    for raw in ({"title": None}, {"title": 123}, {"title": ["x"]}, {"title": True}):
        assert CompositorGraph.from_dict(raw).title == ""
    assert CompositorGraph.from_dict({}).title == ""

    graph = CompositorGraph.default()
    graph.title = "Look A"
    copied = graph.copy()
    assert copied.title == "Look A" and copied is not graph
    copied.title = "Look B"
    assert graph.title == "Look A"

    document = CompositorDocument(graph)
    replacement = CompositorGraph.default()
    replacement.title = "Look C"
    assert document.replace_graph(replacement) is True
    assert document.graph.title == "Look C"
    assert document.undo() is True
    assert document.graph.title == "Look A"
    assert document.redo() is True
    assert document.graph.title == "Look C"


def test_v1_v2_fixtures_load_with_defaults_and_tolerant_malformed_skip():
    legacy = {
        "counter": 4,
        "nodes": [
            {"id": "input-1", "kind": "input", "x": 0, "y": 0, "params": {}},
            {"id": "gamma-2", "kind": "gamma", "x": 100.5, "y": 2.5, "params": {"exponent": 2.2},
             "title_override": "Legacy title"},
            {"id": "viewer-3", "kind": "viewer", "x": 300, "y": 0, "params": {}},
        ],
        "links": [{"source": "input-1", "target": "gamma-2"},
                  {"source": "gamma-2", "target": "viewer-3"}],
    }
    v1 = CompositorGraph.from_dict(legacy)
    assert v1.title == ""
    assert v1.nodes["gamma-2"].muted is False
    assert v1.nodes["gamma-2"].title_override == "Legacy title"
    assert [link.source_socket for link in v1.links] == ["output", "output"]
    assert [link.target_socket for link in v1.links] == ["input", "input"]
    assert v1._counter == 4

    v2 = {
        "version": 2,
        "counter": 2,
        "extra_top": "ignored",
        "nodes": [
            {"id": "input-1", "kind": "input", "x": 0, "y": 0, "params": {}},
            {"id": "exposure-6", "kind": "exposure", "x": 10.5, "y": 20.5,
             "params": {"gain": 2.0, "junk": 9}, "title": "Warm", "muted": True,
             "extra_node": "ignored"},
            {"id": "viewer-8", "kind": "viewer", "x": 30.5, "y": 40.5, "params": {}},
            {"id": "bad-kind", "kind": "not-a-kind", "x": 0, "y": 0, "params": {}},
            {"kind": "exposure", "x": 0, "y": 0, "params": {}},
            {"id": "bad-x", "kind": "exposure", "x": "nope", "y": 0, "params": {}},
            "not-a-node",
        ],
        "links": [
            {"source": "input-1", "target": "exposure-6", "source_socket": "output",
             "target_socket": "input", "extra_link": "ignored"},
            {"source": "exposure-6", "target": "viewer-8", "source_socket": "output",
             "target_socket": "input"},
            {"source": "input-1"},
            {"source": 123, "target": "viewer-8", "source_socket": "output", "target_socket": "input"},
            {"source": "input-1", "target": "viewer-8", "source_socket": 5, "target_socket": "input"},
            "not-a-link",
        ],
    }
    graph = CompositorGraph.from_dict(v2)
    assert set(graph.nodes) == {"input-1", "exposure-6", "viewer-8"}
    assert graph.title == ""
    exposure = graph.nodes["exposure-6"]
    assert exposure.muted is True and exposure.title_override == "Warm"
    assert exposure.params["gain"] == pytest.approx(2.0)
    assert set(exposure.params) == set(default_params("exposure"))
    assert len(graph.links) == 2
    assert graph._counter == 8

    for bad in (None, [], "not a mapping", 42):
        with pytest.raises((TypeError, ValueError)):
            CompositorGraph.from_dict(bad)


def test_tolerant_from_dict_accepts_title_override_alias():
    base = {"id": "exposure-1", "kind": "exposure", "x": 0.0, "y": 0.0,
            "params": {"gain": 1.0}, "muted": False, "title_override": "Alias"}
    loaded = GraphNode.from_dict(base)
    assert loaded.title_override == "Alias"
    assert loaded.to_dict()["title"] == "Alias"
    assert "title_override" not in loaded.to_dict()

    graph_data = _wp61_valid_graph_data()
    alias_node = {"id": "exposure-9", "kind": "exposure", "x": 5.0, "y": 6.0,
                  "params": {"gain": 1.25}, "muted": False, "title_override": "Graph alias"}
    graph_data["nodes"].append(alias_node)
    graph = CompositorGraph.from_dict(graph_data)
    assert graph.nodes["exposure-9"].title_override == "Graph alias"
    assert graph.to_dict()["nodes"][-1]["title"] == "Graph alias"

    assert GraphNode.from_dict({**base, "title": "Primary"}).title_override == "Primary"
    assert GraphNode.from_dict({**base, "title": 123, "title_override": "Alias"}).title_override == ""
    for bad_title in (None, 123, ["x"], True):
        assert GraphNode.from_dict({**base, "title": bad_title}).title_override == ""
    alias_only = {key: value for key, value in base.items() if key != "title_override"}
    for bad_alias in (None, 123, ["x"], True):
        assert GraphNode.from_dict({**alias_only, "title_override": bad_alias}).title_override == ""


def test_document_undo_redo_replaces_preserve_v3_metadata():
    graph = CompositorGraph.default()
    graph.title = "Session look"
    exposure = graph.add_node("exposure", 120.5, 40.25, {"gain": 1.5})
    exposure.title_override = "Grade"
    exposure.muted = True
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, graph.viewer_node().id)
    document = CompositorDocument(graph)
    initial_counter = document.graph._counter

    added = document.add_node("invert", 220.0, 220.0)
    assert added is not None
    assert document.undo() is True
    assert added.id not in document.graph.nodes
    assert document.graph._counter == initial_counter
    assert document.redo() is True
    assert added.id in document.graph.nodes
    assert document.graph.title == "Session look"
    assert document.graph.nodes[exposure.id].title_override == "Grade"
    assert document.graph.nodes[exposure.id].muted is True

    assert document.set_param(exposure.id, "gain", 2.5) is True
    assert document.undo() is True
    assert document.graph.nodes[exposure.id].params["gain"] == pytest.approx(1.5)
    assert document.graph.title == "Session look"
    assert document.redo() is True
    assert document.graph.nodes[exposure.id].params["gain"] == pytest.approx(2.5)
    assert document.graph.nodes[exposure.id].title_override == "Grade"
    assert document.graph.nodes[exposure.id].muted is True
    document.undo()
    document.undo()

    replacement = CompositorGraph.default()
    replacement.title = "Replacement look"
    replacement_node = replacement.add_node("gamma", 150.5, 80.5, {"exponent": 1.8})
    replacement_node.title_override = "Replacement grade"
    replacement_node.muted = True
    replacement.connect(replacement.input_node().id, replacement_node.id)
    replacement.connect(replacement_node.id, replacement.viewer_node().id)
    assert document.replace_graph(replacement) is True
    assert document.graph.title == "Replacement look"
    assert document.graph.nodes[replacement_node.id].title_override == "Replacement grade"
    assert document.graph.nodes[replacement_node.id].muted is True
    assert document.undo() is True
    assert document.graph.title == "Session look"
    assert document.graph.nodes[exposure.id].title_override == "Grade"
    assert document.graph.nodes[exposure.id].muted is True
    assert document.redo() is True
    assert document.graph.title == "Replacement look"
    assert document.graph.nodes[replacement_node.id].muted is True


def test_parse_graph_strict_accepts_valid_v3_and_returns_independent_graph():
    data = _wp61_valid_graph_data()
    original = copy.deepcopy(data)
    parsed = parse_graph_strict(data)
    assert data == original
    assert parsed.to_dict() == data
    assert parse_graph_strict(json.dumps(data)).to_dict() == data
    assert parsed.links == CompositorGraph.from_dict(data).links

    # Input mutations after parsing do not leak into the returned graph.
    exposure_entry = next(entry for entry in data["nodes"] if entry["kind"] == "exposure")
    exposure_entry["params"]["gain"] = 7.5
    exposure_entry["title"] = "Mutated"
    data["title"] = "Mutated"
    assert parsed.title == "Strict fixture"
    node = next(node for node in parsed.nodes.values() if node.kind == "exposure")
    assert node.params["gain"] == pytest.approx(1.75)
    assert node.title_override == "Grade"

    # Missing declared params are filled with defaults; connectivity is not checked by the strict reader.
    minimal = copy.deepcopy(original)
    for entry in minimal["nodes"]:
        if entry["kind"] == "exposure":
            entry["params"] = {}
    minimal["links"] = []
    minimal_graph = parse_graph_strict(minimal)
    minimal_exposure = next(node for node in minimal_graph.nodes.values() if node.kind == "exposure")
    assert minimal_exposure.params == default_params("exposure")
    assert minimal_graph.validate() != []


def test_parse_graph_strict_rejects_each_malformed_shape_without_partial_graph():
    def expect_bad(mutated: dict) -> None:
        snapshot = copy.deepcopy(mutated)
        with pytest.raises(ValueError):
            parse_graph_strict(mutated)
        assert mutated == snapshot

    # Top-level shape and primitive types.
    for key in ("version", "counter", "title", "nodes", "links"):
        data = _wp61_valid_graph_data()
        del data[key]
        expect_bad(data)
    data = _wp61_valid_graph_data()
    data["extra"] = 1
    expect_bad(data)
    for bad_version in (2, True, "3", 3.0, None):
        data = _wp61_valid_graph_data()
        data["version"] = bad_version
        expect_bad(data)
    for bad_counter in (-1, True, 1.0, "1", None):
        data = _wp61_valid_graph_data()
        data["counter"] = bad_counter
        expect_bad(data)
    for bad_title in (None, 123, ["x"], True):
        data = _wp61_valid_graph_data()
        data["title"] = bad_title
        expect_bad(data)
    for bad_list in ({}, "x", None):
        data = _wp61_valid_graph_data()
        data["nodes"] = bad_list
        expect_bad(data)
        data = _wp61_valid_graph_data()
        data["links"] = bad_list
        expect_bad(data)

    # Node shape and primitive types.
    data = _wp61_valid_graph_data()
    data["nodes"][1]["extra"] = 1
    expect_bad(data)
    for key in ("id", "kind", "x", "y", "params", "title", "muted"):
        data = _wp61_valid_graph_data()
        del data["nodes"][1][key]
        expect_bad(data)
    data = _wp61_valid_graph_data()
    data["nodes"][1]["title_override"] = "Alias"
    expect_bad(data)
    for bad_id in ("", 5, None):
        data = _wp61_valid_graph_data()
        data["nodes"][1]["id"] = bad_id
        expect_bad(data)
    data = _wp61_valid_graph_data()
    data["nodes"][2]["id"] = data["nodes"][1]["id"]
    expect_bad(data)
    for bad_kind in ("not-a-kind", 5, None):
        data = _wp61_valid_graph_data()
        data["nodes"][1]["kind"] = bad_kind
        expect_bad(data)
    for bad_coord in (True, "1", float("inf"), float("nan"), None):
        data = _wp61_valid_graph_data()
        data["nodes"][1]["x"] = bad_coord
        expect_bad(data)
        data = _wp61_valid_graph_data()
        data["nodes"][1]["y"] = bad_coord
        expect_bad(data)
    for bad_params in ([], "x", None):
        data = _wp61_valid_graph_data()
        data["nodes"][1]["params"] = bad_params
        expect_bad(data)
    data = _wp61_valid_graph_data()
    data["nodes"][1]["params"]["bogus"] = 1
    expect_bad(data)
    data = _wp61_valid_graph_data()
    data["nodes"][1]["params"]["gain"] = True
    expect_bad(data)
    for bad_gain in ("1.0", None, 0.0, 8.1, float("nan")):
        data = _wp61_valid_graph_data()
        data["nodes"][1]["params"]["gain"] = bad_gain
        expect_bad(data)
    for bad_muted in (1, 0, "false", None):
        data = _wp61_valid_graph_data()
        data["nodes"][1]["muted"] = bad_muted
        expect_bad(data)
    data = _wp61_valid_graph_data()
    data["nodes"][1]["title"] = 123
    expect_bad(data)

    # ParamSpec validation for int, bool, enum, colour, text/file kinds.
    def graph_data_with_node(kind: str, params: dict) -> dict:
        graph = CompositorGraph.default()
        node = graph.add_node(kind, 10.0, 20.0, params)
        data = graph.to_dict()
        entry = next(e for e in data["nodes"] if e["id"] == node.id)
        entry["params"].update(params)
        return data

    int_data = graph_data_with_node("time", {"frame": 1})
    int_entry = next(entry for entry in int_data["nodes"] if entry["kind"] == "time")
    for bad in (True, 1.5, "1", -1, 100001):
        mutated = copy.deepcopy(int_data)
        next(entry for entry in mutated["nodes"] if entry["kind"] == "time")["params"]["frame"] = bad
        expect_bad(mutated)
    assert int_entry["kind"] == "time"

    bool_data = graph_data_with_node("tile", {"mirror": True})
    for bad in (1, 0, "true", None):
        mutated = copy.deepcopy(bool_data)
        next(entry for entry in mutated["nodes"] if entry["kind"] == "tile")["params"]["mirror"] = bad
        expect_bad(mutated)

    enum_data = graph_data_with_node("mix", {"blend": "Screen"})
    for bad in ("Bogus", 1, None):
        mutated = copy.deepcopy(enum_data)
        next(entry for entry in mutated["nodes"] if entry["kind"] == "mix")["params"]["blend"] = bad
        expect_bad(mutated)

    colour_data = graph_data_with_node("shape", {"color": "#ff8800"})
    for bad in ("not-a-colour", "#12345", 123, None):
        mutated = copy.deepcopy(colour_data)
        next(entry for entry in mutated["nodes"] if entry["kind"] == "shape")["params"]["color"] = bad
        expect_bad(mutated)

    file_data = graph_data_with_node("read_image", {"path": "a.png"})
    for bad in (123, None, ["a.png"]):
        mutated = copy.deepcopy(file_data)
        next(entry for entry in mutated["nodes"] if entry["kind"] == "read_image")["params"]["path"] = bad
        expect_bad(mutated)

    # Link shape, endpoints, sockets, compatibility, duplicates, self-links and cycles.
    data = _wp61_valid_graph_data()
    data["links"][0]["extra"] = 1
    expect_bad(data)
    for key in ("source", "target", "source_socket", "target_socket"):
        data = _wp61_valid_graph_data()
        del data["links"][0][key]
        expect_bad(data)
    for index, key in (("source", "source"), ("target", "target"),
                       ("source_socket", "source_socket"), ("target_socket", "target_socket")):
        data = _wp61_valid_graph_data()
        data["links"][0][key] = 5
        expect_bad(data)
    data = _wp61_valid_graph_data()
    data["links"][0]["source"] = "missing-1"
    expect_bad(data)
    data = _wp61_valid_graph_data()
    data["links"][0]["target_socket"] = "no-such-socket"
    expect_bad(data)
    data = _wp61_valid_graph_data()
    data["links"][0]["source_socket"] = "no-such-socket"
    expect_bad(data)
    data = _wp61_valid_graph_data()
    data["links"].append({"source": "input-1", "target": "viewer-2",
                          "source_socket": "output", "target_socket": "input"})
    expect_bad(data)
    data = _wp61_valid_graph_data()
    data["links"].append({"source": "exposure-3", "target": "viewer-2",
                          "source_socket": "output", "target_socket": "input"})
    # Duplicate target socket even from another source.
    expect_bad(data)
    data = _wp61_valid_graph_data()
    data["links"].append({"source": "exposure-3", "target": "exposure-3",
                          "source_socket": "output", "target_socket": "input"})
    expect_bad(data)
    cycle = CompositorGraph.default()
    first = cycle.add_node("exposure", 10, 10)
    second = cycle.add_node("invert", 20, 20)
    cycle.connect(cycle.input_node().id, first.id)
    cycle.connect(first.id, second.id)
    cycle.connect(second.id, cycle.viewer_node().id)
    cycle_data = cycle.to_dict()
    cycle_data["links"].append({"source": second.id, "target": first.id,
                                "source_socket": "output", "target_socket": "input"})
    expect_bad(cycle_data)

    # Non-JSON and non-object JSON inputs raise ValueError.
    for bad_text in ("{bad json", "", "[]", "123", "null"):
        with pytest.raises(ValueError):
            parse_graph_strict(bad_text)
    for bad_value in (None, [], 123):
        with pytest.raises(ValueError):
            parse_graph_strict(bad_value)


def test_strict_reader_does_not_apply_to_qsettings_undo_tolerance(monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings

    import fractalchemy.compositor as compositor_package
    import fractalchemy.compositor.graph as graph_module
    from fractalchemy.compositor.io import load_graph, load_presets, save_graph, save_preset

    def explode(*_args, **_kwargs):
        raise AssertionError("strict reader must not be used for QSettings/presets/undo")

    monkeypatch.setattr(graph_module, "parse_graph_strict", explode)
    monkeypatch.setattr(compositor_package, "parse_graph_strict", explode)

    graph = CompositorGraph.default()
    graph.title = "Tolerant session"
    exposure = graph.add_node("exposure", 120.0, 80.0, {"gain": 1.5})
    exposure.title_override = "Warm"
    exposure.muted = True
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, graph.viewer_node().id)

    document = CompositorDocument(graph)
    assert document.set_muted(exposure.id, False) is True
    assert document.undo() is True
    assert document.graph.nodes[exposure.id].muted is True
    assert document.graph.title == "Tolerant session"
    assert document.set_param(exposure.id, "gain", 2.5) is True
    assert document.undo() is True
    assert document.graph.nodes[exposure.id].params["gain"] == pytest.approx(1.5)

    settings = QSettings(str(tmp_path / "tolerant.ini"), QSettings.Format.IniFormat)
    save_graph(settings, "/a/muted.exr", graph)
    save_preset(settings, "Tolerant preset", graph)
    corrupted = graph.to_dict()
    corrupted["extra"] = {"still": "tolerated"}
    for entry in corrupted["nodes"]:
        entry["extra_node"] = 1
        entry.pop("muted", None)
    corrupted["nodes"].append({"id": "bad", "kind": "nope", "x": 0, "y": 0, "params": {}})
    corrupted["links"].append({"source": "missing", "target": "viewer-2"})
    import json
    settings.setValue("compositor/graphs", json.dumps({"/a/corrupt.exr": corrupted}))
    settings.setValue("compositor/presets", json.dumps({"Corrupt preset": corrupted}))

    loaded = load_graph(settings, "/a/corrupt.exr")
    assert "bad" not in loaded.nodes
    assert all(node.muted is False for node in loaded.nodes.values())
    presets = load_presets(settings)
    assert list(presets) == ["Corrupt preset"]
    assert "bad" not in presets["Corrupt preset"].nodes
