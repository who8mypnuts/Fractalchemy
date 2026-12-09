"""The compositor's typed sockets, multi-port nodes, multi-viewer evaluation and node library.

The legacy single-image API is covered by `test_compositor.py`; this file pins the wider contract:
typed links with safe implicit conversions only, several inputs and outputs per node, several Output
nodes, generators at the project resolution, v1 graph migration, and a broad node library whose every
kind actually runs.
"""

from __future__ import annotations

import numpy as np
import pytest

from fractalchemy.compositor import (CompositorGraph, Link, evaluate, evaluate_all, recipe, sockets_compatible)
from fractalchemy.compositor.graph import CompositorGraph as GraphAlias
from fractalchemy.compositor.nodes import (ADDABLE_KINDS, NODE_KINDS, EvalContext, SocketType, default_params,
                                           image_value, mask_value, process_node, scalar_value, vector_value)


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
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    read = graph.add_node("read_image", 200, 0, {"path": str(tmp_path / "missing.png")})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(read.id, viewer.id)
    out = evaluate(graph, _pixels(0.0))
    assert out is not None and out.shape == (12, 16, 4) and float(out[..., 3].max()) == 0.0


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


# --- serialisation --------------------------------------------------------------------------------------------
def test_serialisation_keeps_every_socket_and_round_trips():
    graph = CompositorGraph.default()
    mix = graph.add_node("mix", 200, 200)
    graph.connect(graph.input_node().id, mix.id, "output", "fg")
    graph.connect(graph.input_node().id, mix.id, "output", "bg")
    data = graph.to_dict()
    assert data["version"] == 2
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
