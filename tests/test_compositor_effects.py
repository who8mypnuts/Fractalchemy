"""Effect fragments: schema, validation, extract/apply, built-ins and files (WP6-4/WP6-5)."""

from __future__ import annotations

import builtins
import copy
import importlib.resources
import json
import os
from pathlib import Path

import numpy as np
import pytest

from fractalchemy.compositor import (NODE_KINDS, CompositorDocument, CompositorGraph, EffectFragment, GraphNode,
                                     Link, apply_effect_to_graph, builtin_effects, ensure_effect_extension,
                                     evaluate_job, extract_effect, load_effect_file, save_effect_file,
                                     sockets_compatible)
from fractalchemy.compositor.effects import (EFFECT_FORMAT, EFFECT_FORMAT_VERSION, VIRTUAL_INPUT_ID,
                                             VIRTUAL_OUTPUT_ID, _load_builtin_directory)


def valid_fragment_dict() -> dict:
    return {
        "format": EFFECT_FORMAT,
        "version": EFFECT_FORMAT_VERSION,
        "name": "Café Look ☕",
        "title": "Café Look ☕",
        "description": "A test fragment",
        "nodes": [
            {"id": "__input__", "kind": "__effect_input__", "x": 0.0, "y": 0.0, "params": {},
             "title": "Input", "muted": False},
            {"id": "exposure-10", "kind": "exposure", "x": 100.0, "y": 20.0, "params": {"gain": 2.0},
             "title": "Grade", "muted": True},
            {"id": "blur-11", "kind": "blur", "x": 220.0, "y": 40.0, "params": {"radius": 4.0},
             "title": "", "muted": False},
            {"id": "__output__", "kind": "__effect_output__", "x": 340.0, "y": 20.0, "params": {},
             "title": "Output", "muted": False},
        ],
        "links": [
            {"source": "__input__", "target": "exposure-10", "source_socket": "output",
             "target_socket": "input"},
            {"source": "exposure-10", "target": "blur-11", "source_socket": "output",
             "target_socket": "input"},
            {"source": "blur-11", "target": "__output__", "source_socket": "output",
             "target_socket": "input"},
        ],
    }


def utility_fragment_dict(*, muted_exposure: bool = False) -> dict:
    nodes = [
        {"id": "__input__", "kind": "__effect_input__", "x": 0.0, "y": 0.0, "params": {},
         "title": "Input", "muted": False},
    ]
    links = []
    previous = "__input__"
    previous_socket = "output"
    if muted_exposure:
        nodes.append({"id": "exposure-1", "kind": "exposure", "x": 80.0, "y": 0.0,
                      "params": {"gain": 2.0}, "title": "Muted Grade", "muted": True})
        links.append({"source": previous, "target": "exposure-1", "source_socket": previous_socket,
                      "target_socket": "input"})
        previous, previous_socket = "exposure-1", "output"
    nodes.extend([
        {"id": "separate-2", "kind": "separate_rgb", "x": 180.0, "y": 0.0, "params": {},
         "title": "", "muted": False},
        {"id": "math-3", "kind": "math", "x": 280.0, "y": 0.0,
         "params": {"operation": "Multiply", "value": 2.0}, "title": "", "muted": False},
        {"id": "combine-4", "kind": "combine_pass", "x": 380.0, "y": 0.0, "params": {},
         "title": "", "muted": False},
        {"id": "__output__", "kind": "__effect_output__", "x": 480.0, "y": 0.0, "params": {},
         "title": "Output", "muted": False},
    ])
    links.extend([
        {"source": previous, "target": "separate-2", "source_socket": previous_socket,
         "target_socket": "input"},
        {"source": "separate-2", "target": "math-3", "source_socket": "r", "target_socket": "input"},
        {"source": "math-3", "target": "combine-4", "source_socket": "output", "target_socket": "r"},
        {"source": "combine-4", "target": "__output__", "source_socket": "output",
         "target_socket": "input"},
    ])
    return {
        "format": EFFECT_FORMAT,
        "version": EFFECT_FORMAT_VERSION,
        "name": "Utility",
        "title": "Utility",
        "description": "",
        "nodes": nodes,
        "links": links,
    }


def _bottom_link(graph: CompositorGraph, target_kind: str = "viewer") -> Link:
    viewer_ids = {node.id for node in graph.viewer_nodes()} if target_kind == "viewer" else set()
    return next(link for link in graph.links if link.target in viewer_ids)


# --- WP6-4: fragment structure, validation, extract and apply ----------------------------------------------------
def test_effect_fragment_to_from_dict_and_validation_roundtrip():
    data = valid_fragment_dict()
    fragment = EffectFragment.from_dict(data)
    assert fragment.validate() == []
    assert fragment.to_dict() == data
    assert fragment.name == data["name"] and fragment.title == data["title"]
    assert fragment.description == data["description"]
    assert fragment.format == EFFECT_FORMAT and fragment.version == EFFECT_FORMAT_VERSION
    assert fragment.to_dict() is not data
    by_id = {node.id: node for node in fragment.nodes}
    assert by_id["exposure-10"].muted is True
    assert by_id["__input__"].title == "Input" and by_id["__output__"].title == "Output"
    assert by_id["__input__"].params == {} and by_id["__output__"].params == {}

    # Fresh objects: mutating the source mapping or exported mapping never affects the fragment.
    data["nodes"][1]["params"]["gain"] = 7.0
    data["nodes"][1]["title"] = "Changed"
    assert fragment.to_dict()["nodes"][1]["params"]["gain"] == 2.0
    exported = fragment.to_dict()
    exported["nodes"][1]["params"]["gain"] = 9.0
    assert fragment.to_dict()["nodes"][1]["params"]["gain"] == 2.0
    clone = fragment.copy()
    assert clone is not fragment and clone.to_dict() == fragment.to_dict()
    clone.nodes[1].params["gain"] = 3.0
    assert fragment.nodes[1].params["gain"] == 2.0

    # Scalar utility/channel nodes are allowed when their typed links are compatible.
    utility_data = utility_fragment_dict()
    utility = EffectFragment.from_dict(utility_data)
    assert utility.to_dict() == utility_data
    kinds = {node.kind for node in utility.nodes}
    assert "math" in kinds and "separate_rgb" in kinds
    graph = CompositorGraph.default()
    apply_effect_to_graph(graph, utility, graph.links[0])
    assert graph.validate() == []


def _invalid_fragment(case: str) -> dict:
    data = copy.deepcopy(valid_fragment_dict())
    nodes = data["nodes"]
    links = data["links"]
    by_id = {node["id"]: node for node in nodes}
    if case == "missing-virtual-input":
        nodes.remove(by_id["__input__"])
    elif case == "missing-virtual-output":
        nodes.remove(by_id["__output__"])
    elif case == "extra-virtual-input":
        nodes.append(copy.deepcopy(by_id["__input__"]))
    elif case == "extra-virtual-output":
        nodes.append(copy.deepcopy(by_id["__output__"]))
    elif case == "wrong-virtual-input-id":
        by_id["__input__"]["id"] = "__other__"
    elif case == "wrong-virtual-output-kind":
        by_id["__output__"]["kind"] = "__effect_input__"
    elif case == "virtual-input-incoming":
        links.append({"source": "exposure-10", "target": "__input__", "source_socket": "output",
                      "target_socket": "input"})
    elif case == "virtual-output-outgoing":
        links.append({"source": "__output__", "target": "exposure-10", "source_socket": "output",
                      "target_socket": "input"})
    elif case == "zero-real-nodes":
        data["nodes"] = [by_id["__input__"], by_id["__output__"]]
        data["links"] = []
    elif case == "protected-input":
        by_id["exposure-10"].update({"kind": "input", "params": {}, "title": "", "muted": False})
    elif case == "protected-viewer":
        by_id["exposure-10"].update({"kind": "viewer", "params": {}, "title": "", "muted": False})
    elif case == "unknown-kind":
        by_id["exposure-10"]["kind"] = "not-a-kind"
    elif case == "duplicate-ids":
        by_id["blur-11"]["id"] = "exposure-10"
    elif case == "unknown-param":
        by_id["exposure-10"]["params"] = {"gain": 2.0, "bogus": 1}
    elif case == "missing-param":
        by_id["exposure-10"]["params"] = {}
    elif case == "invalid-param":
        by_id["exposure-10"]["params"] = {"gain": "loud"}
    elif case == "out-of-range-param":
        by_id["exposure-10"]["params"] = {"gain": 99.0}
    elif case == "invalid-enum":
        by_id["exposure-10"].update({"kind": "mirror", "params": {"axis": "Diagonal"}})
    elif case == "invalid-colour":
        by_id["exposure-10"].update({"kind": "chroma_key", "params": {
            "key": "not-a-colour", "tolerance": 0.1, "softness": 0.05, "despill": 0.5}})
    elif case == "dangling-source":
        links[1]["source"] = "missing-node"
    elif case == "dangling-target":
        links[1]["target"] = "missing-node"
    elif case == "unknown-source-socket":
        links[0]["source_socket"] = "nope"
    elif case == "unknown-target-socket":
        links[0]["target_socket"] = "nope"
    elif case == "incompatible-sockets":
        data["nodes"] = [
            {"id": "__input__", "kind": "__effect_input__", "x": 0.0, "y": 0.0, "params": {},
             "title": "Input", "muted": False},
            {"id": "displace-1", "kind": "displace", "x": 100.0, "y": 0.0,
             "params": {"amount": 20.0}, "title": "", "muted": False},
            {"id": "mask-2", "kind": "constant_mask", "x": 100.0, "y": 100.0,
             "params": {"value": 1.0}, "title": "", "muted": False},
            {"id": "__output__", "kind": "__effect_output__", "x": 220.0, "y": 0.0, "params": {},
             "title": "Output", "muted": False},
        ]
        data["links"] = [
            {"source": "__input__", "target": "displace-1", "source_socket": "output",
             "target_socket": "input"},
            {"source": "mask-2", "target": "displace-1", "source_socket": "matte",
             "target_socket": "vector"},
            {"source": "displace-1", "target": "__output__", "source_socket": "output",
             "target_socket": "input"},
        ]
    elif case == "cycle":
        data["nodes"] = [
            {"id": "__input__", "kind": "__effect_input__", "x": 0.0, "y": 0.0, "params": {},
             "title": "Input", "muted": False},
            {"id": "mix-1", "kind": "mix", "x": 100.0, "y": 0.0,
             "params": {"blend": "Over", "factor": 1.0}, "title": "", "muted": False},
            {"id": "invert-2", "kind": "invert", "x": 200.0, "y": 0.0,
             "params": {"channels": "RGB"}, "title": "", "muted": False},
            {"id": "__output__", "kind": "__effect_output__", "x": 300.0, "y": 0.0, "params": {},
             "title": "Output", "muted": False},
        ]
        data["links"] = [
            {"source": "__input__", "target": "mix-1", "source_socket": "output", "target_socket": "fg"},
            {"source": "mix-1", "target": "invert-2", "source_socket": "output", "target_socket": "input"},
            {"source": "invert-2", "target": "mix-1", "source_socket": "output", "target_socket": "bg"},
            {"source": "mix-1", "target": "__output__", "source_socket": "output", "target_socket": "input"},
        ]
    elif case == "two-input-boundaries":
        links.append({"source": "__input__", "target": "blur-11", "source_socket": "output",
                      "target_socket": "input"})
    elif case == "two-output-boundaries":
        links.append({"source": "exposure-10", "target": "__output__", "source_socket": "output",
                      "target_socket": "input"})
    elif case == "non-image-boundary":
        data["nodes"] = [
            {"id": "__input__", "kind": "__effect_input__", "x": 0.0, "y": 0.0, "params": {},
             "title": "Input", "muted": False},
            {"id": "combine-1", "kind": "combine_rgb", "x": 100.0, "y": 0.0, "params": {},
             "title": "", "muted": False},
            {"id": "__output__", "kind": "__effect_output__", "x": 220.0, "y": 0.0, "params": {},
             "title": "Output", "muted": False},
        ]
        data["links"] = [
            {"source": "__input__", "target": "combine-1", "source_socket": "output",
             "target_socket": "r"},
            {"source": "combine-1", "target": "__output__", "source_socket": "output",
             "target_socket": "input"},
        ]
    elif case == "disconnected-node":
        nodes.insert(3, {"id": "gamma-9", "kind": "gamma", "x": 0.0, "y": 100.0,
                         "params": {"exponent": 1.0}, "title": "", "muted": False})
    elif case == "nodes-not-list":
        data["nodes"] = "bad"
    elif case == "links-not-list":
        data["links"] = {}
    elif case == "version-0":
        data["version"] = 0
    elif case == "version-2":
        data["version"] = 2
    elif case == "version-bool":
        data["version"] = True
    elif case == "wrong-format":
        data["format"] = "other-format"
    elif case == "missing-top-key":
        data.pop("description")
    elif case == "extra-top-key":
        data["extra"] = 1
    else:
        raise AssertionError(f"unknown case {case}")
    return data


@pytest.mark.parametrize("case", [
    "missing-virtual-input", "missing-virtual-output", "extra-virtual-input", "extra-virtual-output",
    "wrong-virtual-input-id", "wrong-virtual-output-kind", "virtual-input-incoming",
    "virtual-output-outgoing", "zero-real-nodes", "protected-input", "protected-viewer", "unknown-kind",
    "duplicate-ids", "unknown-param", "missing-param", "invalid-param", "out-of-range-param",
    "invalid-enum", "invalid-colour", "dangling-source", "dangling-target", "unknown-source-socket",
    "unknown-target-socket", "incompatible-sockets", "cycle", "two-input-boundaries",
    "two-output-boundaries", "non-image-boundary", "disconnected-node", "nodes-not-list", "links-not-list",
    "version-0", "version-2", "version-bool", "wrong-format", "missing-top-key", "extra-top-key",
])
def test_effect_validation_rejects_each_invalid_structure(case):
    data = _invalid_fragment(case)
    snapshot = copy.deepcopy(data)
    with pytest.raises(ValueError):
        EffectFragment.from_dict(data)
    assert data == snapshot


def test_extract_effect_two_node_and_multi_input_selection():
    graph = CompositorGraph()
    source = graph.add_node("input", 40.0, 140.0)
    exposure = graph.add_node("exposure", 200.0, 150.0, {"gain": 2.0})
    exposure.title_override = "Bright"
    exposure.muted = True
    blur = graph.add_node("blur", 360.0, 170.0, {"radius": 3.0})
    viewer = graph.add_node("viewer", 520.0, 130.0)
    graph.connect(source.id, exposure.id)
    graph.connect(exposure.id, blur.id)
    graph.connect(blur.id, viewer.id)
    snapshot = graph.to_dict()

    fragment = extract_effect(graph, [exposure.id, blur.id], name="Chain")
    assert fragment.validate() == []
    assert fragment.name == fragment.title == "Chain"
    assert fragment.description == ""
    real_ids = [node.id for node in fragment.nodes if node.id not in (VIRTUAL_INPUT_ID, VIRTUAL_OUTPUT_ID)]
    assert real_ids == [exposure.id, blur.id]
    by_id = {node.id: node for node in fragment.nodes}
    assert by_id[exposure.id].title_override == "Bright" and by_id[exposure.id].muted is True
    assert by_id[exposure.id].params == exposure.params
    assert by_id[blur.id].params == blur.params
    links = fragment.to_dict()["links"]
    assert {"source": "__input__", "target": exposure.id, "source_socket": "output",
            "target_socket": "input"} in links
    assert {"source": blur.id, "target": "__output__", "source_socket": "output",
            "target_socket": "input"} in links
    assert {"source": exposure.id, "target": blur.id, "source_socket": "output",
            "target_socket": "input"} in links
    assert len(links) == 3
    min_x = min(node.x for node in fragment.nodes if node.id not in (VIRTUAL_INPUT_ID, VIRTUAL_OUTPUT_ID))
    min_y = min(node.y for node in fragment.nodes if node.id not in (VIRTUAL_INPUT_ID, VIRTUAL_OUTPUT_ID))
    assert min_x == pytest.approx(0.0, abs=1e-6) and min_y == pytest.approx(0.0, abs=1e-6)
    assert graph.to_dict() == snapshot

    target_graph = CompositorGraph.default()
    apply_effect_to_graph(target_graph, fragment, target_graph.links[0])
    assert target_graph.validate() == []

    multi = CompositorGraph()
    source = multi.add_node("input", 0.0, 0.0)
    mix = multi.add_node("mix", 200.0, 0.0)
    gradient = multi.add_node("gradient", 200.0, 120.0)
    viewer = multi.add_node("viewer", 400.0, 0.0)
    multi.connect(source.id, mix.id, "output", "fg")
    multi.connect(gradient.id, mix.id, "output", "bg")
    multi.connect(mix.id, viewer.id)
    multi_fragment = extract_effect(multi, [mix.id, gradient.id], name="Two")
    assert multi_fragment.validate() == []
    multi_links = multi_fragment.to_dict()["links"]
    assert {"source": "__input__", "target": mix.id, "source_socket": "output", "target_socket": "fg"} in multi_links
    assert {"source": gradient.id, "target": mix.id, "source_socket": "output", "target_socket": "bg"} in multi_links
    assert {"source": mix.id, "target": "__output__", "source_socket": "output", "target_socket": "input"} in multi_links
    target_graph = CompositorGraph.default()
    apply_effect_to_graph(target_graph, multi_fragment, target_graph.links[0])
    assert target_graph.validate() == []
    with pytest.raises(ValueError) as error:
        extract_effect(multi, [mix.id], name="OnlyMix")
    assert "incoming" in str(error.value).lower() and "2" in str(error.value)


def test_extract_effect_rejects_zero_or_multiple_boundaries_and_disconnected():
    graph = CompositorGraph()
    source = graph.add_node("input", 0.0, 0.0)
    exposure = graph.add_node("exposure", 100.0, 0.0)
    blur = graph.add_node("blur", 200.0, 0.0)
    viewer = graph.add_node("viewer", 300.0, 0.0)
    graph.connect(source.id, exposure.id)
    graph.connect(exposure.id, blur.id)
    graph.connect(blur.id, viewer.id)
    gradient = graph.add_node("gradient", 100.0, 150.0)
    snapshot = graph.to_dict()

    cases = [
        ([gradient.id], "0"),
        ([source.id], "cannot"),
        ([viewer.id], "cannot"),
        ([exposure.id, source.id], "cannot"),
        (["missing-id"], "unknown"),
    ]
    for selection, token in cases:
        with pytest.raises(ValueError) as error:
            extract_effect(graph, selection, name="Bad")
        assert token in str(error.value).lower()
        assert graph.to_dict() == snapshot

    two_in = CompositorGraph()
    source = two_in.add_node("input", 0.0, 0.0)
    mix = two_in.add_node("mix", 200.0, 0.0)
    gradient = two_in.add_node("gradient", 200.0, 120.0)
    viewer = two_in.add_node("viewer", 400.0, 0.0)
    two_in.connect(source.id, mix.id, "output", "fg")
    two_in.connect(gradient.id, mix.id, "output", "bg")
    two_in.connect(mix.id, viewer.id)
    with pytest.raises(ValueError) as error:
        extract_effect(two_in, [mix.id], name="Bad")
    assert "incoming" in str(error.value).lower() and "2" in str(error.value)

    two_out = CompositorGraph()
    source = two_out.add_node("input", 0.0, 0.0)
    exposure = two_out.add_node("exposure", 100.0, 0.0)
    viewer_a = two_out.add_node("viewer", 300.0, 0.0)
    viewer_b = two_out.add_node("viewer", 300.0, 100.0)
    two_out.connect(source.id, exposure.id)
    two_out.connect(exposure.id, viewer_a.id)
    two_out.connect(exposure.id, viewer_b.id)
    with pytest.raises(ValueError) as error:
        extract_effect(two_out, [exposure.id], name="Bad")
    assert "outgoing" in str(error.value).lower() and "2" in str(error.value)

    disconnected = CompositorGraph()
    source = disconnected.add_node("input", 0.0, 0.0)
    exposure = disconnected.add_node("exposure", 100.0, 0.0)
    viewer = disconnected.add_node("viewer", 300.0, 0.0)
    gradient = disconnected.add_node("gradient", 100.0, 150.0)
    disconnected.connect(source.id, exposure.id)
    disconnected.connect(exposure.id, viewer.id)
    before = disconnected.to_dict()
    with pytest.raises(ValueError):
        extract_effect(disconnected, [exposure.id, gradient.id], name="Bad")
    assert disconnected.to_dict() == before


def test_apply_effect_to_graph_fresh_ids_positions_links_and_independence():
    graph = CompositorGraph.default()
    original_nodes = list(graph.nodes)
    source = graph.input_node()
    viewer = graph.viewer_node()
    fragment_data = valid_fragment_dict()
    fragment = EffectFragment.from_dict(fragment_data)
    fragment_snapshot = fragment.to_dict()
    inserted = apply_effect_to_graph(graph, fragment, graph.links[0])
    assert len(inserted) == 2
    assert len(graph.nodes) == len(original_nodes) + 2
    assert all(node_id not in original_nodes for node_id in inserted)
    assert inserted[0].startswith("exposure-") and inserted[1].startswith("blur-")
    assert graph._counter >= 4
    assert graph.links[0].source == source.id and graph.links[0].target == inserted[0]
    assert graph.links[0].source_socket == "output" and graph.links[0].target_socket == "input"
    internal = [link for link in graph.links if link.source == inserted[0] and link.target == inserted[1]]
    assert internal and internal[0].source_socket == "output" and internal[0].target_socket == "input"
    assert any(link.source == inserted[1] and link.target == viewer.id and link.target_socket == "input"
               for link in graph.links)
    assert not any(link.source == source.id and link.target == viewer.id for link in graph.links)
    assert graph.validate() == []
    first, second = (graph.nodes[node_id] for node_id in inserted)
    assert first.params == {"gain": 2.0} and second.params == {"radius": 4.0}
    assert first.params is not second.params
    assert first.muted is True and first.title_override == "Grade"
    assert all(np.isfinite((node.x, node.y)).all() for node in (first, second))
    assert fragment.to_dict() == fragment_snapshot

    before_first = {node_id: graph.nodes[node_id].to_dict() for node_id in inserted}
    target_link = _bottom_link(graph)
    second_inserted = apply_effect_to_graph(graph, fragment, target_link)
    assert len(second_inserted) == 2 and not set(second_inserted) & set(inserted)
    assert len(graph.nodes) == len(original_nodes) + 4
    assert {node_id: graph.nodes[node_id].to_dict() for node_id in inserted} == before_first
    assert internal[0] in graph.links
    # Independent params: mutating one new node never changes the fragment or another node.
    graph.nodes[second_inserted[0]].params["gain"] = 9.0
    assert fragment.nodes[1].params["gain"] == 2.0
    assert graph.nodes[inserted[0]].params["gain"] == 2.0
    assert fragment.to_dict() == fragment_snapshot


def _scalar_graph() -> tuple[CompositorGraph, Link]:
    graph = CompositorGraph()
    time = graph.add_node("time", 0.0, 0.0)
    math = graph.add_node("math", 100.0, 0.0)
    graph.connect(time.id, math.id, "output", "input")
    return graph, graph.links[0]


def _invalid_fragment_object(kind: str) -> EffectFragment:
    valid = EffectFragment.from_dict(valid_fragment_dict())
    if kind == "cyclic":
        graph = CompositorGraph()
        a = graph.add_node("gamma", 0.0, 0.0)
        b = graph.add_node("gamma", 100.0, 0.0)
        nodes = [
            GraphNode(VIRTUAL_INPUT_ID, "__effect_input__", 0, 0, {}, "Input", False),
            a.copy(), b.copy(),
            GraphNode(VIRTUAL_OUTPUT_ID, "__effect_output__", 200, 0, {}, "Output", False),
        ]
        # Make the direct fragment cyclic through the output boundary and a second path.
        links = [
            Link(VIRTUAL_INPUT_ID, a.id, "output", "input"),
            Link(a.id, b.id, "output", "input"),
            Link(b.id, a.id, "output", "input"),
            Link(b.id, VIRTUAL_OUTPUT_ID, "output", "input"),
        ]
        return EffectFragment("Bad", "Bad", "", nodes, links)
    if kind == "disconnected":
        extra = GraphNode("gamma-77", "gamma", 0, 200, {"exponent": 1.0}, "", False)
        return EffectFragment(valid.name, valid.title, valid.description,
                              [*valid.nodes, extra], list(valid.links))
    if kind == "bad-boundary":
        return EffectFragment(valid.name, valid.title, valid.description,
                              [node for node in valid.nodes if node.id != VIRTUAL_OUTPUT_ID],
                              [link for link in valid.links if link.target != VIRTUAL_OUTPUT_ID])
    raise AssertionError(kind)


@pytest.mark.parametrize("case", ["stale-link", "scalar-link", "missing-target-socket", "incompatible-link",
                                  "invalid-cyclic", "invalid-disconnected", "invalid-bad-boundary"])
def test_apply_effect_invalid_link_or_fragment_leaves_graph_unchanged(case):
    fragment = EffectFragment.from_dict(valid_fragment_dict())
    if case == "stale-link":
        graph = CompositorGraph.default()
        link = Link(graph.input_node().id, graph.viewer_node().id, "output", "nope")
    elif case == "scalar-link":
        graph, link = _scalar_graph()
    elif case == "missing-target-socket":
        graph = CompositorGraph.default()
        source, viewer = graph.input_node().id, graph.viewer_node().id
        link = Link(source, viewer, "output", "nope")
        graph.links[0] = link
    elif case == "incompatible-link":
        graph = CompositorGraph()
        source = graph.add_node("input", 0.0, 0.0)
        displace = graph.add_node("displace", 100.0, 0.0)
        viewer = graph.add_node("viewer", 200.0, 0.0)
        link = Link(source.id, displace.id, "output", "vector")
        graph.links.append(link)
        graph.links.append(Link(displace.id, viewer.id, "output", "input"))
    elif case == "invalid-cyclic":
        graph = CompositorGraph.default()
        link = graph.links[0]
        fragment = _invalid_fragment_object("cyclic")
    elif case == "invalid-disconnected":
        graph = CompositorGraph.default()
        link = graph.links[0]
        fragment = _invalid_fragment_object("disconnected")
    else:
        graph = CompositorGraph.default()
        link = graph.links[0]
        fragment = _invalid_fragment_object("bad-boundary")
    document = CompositorDocument(graph)
    snapshot = graph.to_dict()
    counter = graph._counter
    with pytest.raises(ValueError):
        apply_effect_to_graph(graph, fragment, link)
    assert graph.to_dict() == snapshot
    assert graph._counter == counter
    if case != "stale-link":
        assert link in graph.links
    assert not document.can_undo and not document.can_redo
    with pytest.raises(ValueError):
        document.apply_effect(link, fragment)
    assert graph.to_dict() == snapshot and not document.can_undo and not document.can_redo


def test_document_apply_effect_one_undo_step_redo_and_listener():
    document = CompositorDocument(CompositorGraph.default())
    fragment = EffectFragment.from_dict(valid_fragment_dict())
    original = document.graph.to_dict()
    link = document.graph.links[0]
    notifications: list[int] = []
    document.add_listener(lambda: notifications.append(1))
    inserted = document.apply_effect(link, fragment)
    assert len(inserted) == 2
    assert document.can_undo is True and document.can_redo is False
    assert notifications == [1]
    applied = document.graph.to_dict()
    assert document.undo() is True
    assert document.graph.to_dict() == original
    assert notifications == [1, 1]
    assert document.redo() is True
    assert document.graph.to_dict() == applied
    assert notifications == [1, 1, 1]

    assert document.undo() is True
    assert document.graph.to_dict() == original
    again = document.apply_effect(document.graph.links[0], fragment)
    assert len(again) == len(inserted)
    assert document.graph.to_dict() == applied
    assert notifications == [1, 1, 1, 1, 1]

    before_invalid = document.graph.to_dict()
    history_depth = len(document._undo)
    notifications_before = len(notifications)
    with pytest.raises(ValueError):
        document.apply_effect(Link("input-1", "viewer-2", "output", "missing"), fragment)
    with pytest.raises(ValueError):
        document.apply_effect(document.graph.links[0], _invalid_fragment_object("disconnected"))
    assert document.graph.to_dict() == before_invalid
    assert len(document._undo) == history_depth
    assert len(notifications) == notifications_before


def test_effect_apply_preserves_muted_and_utility_nodes():
    fragment = EffectFragment.from_dict(utility_fragment_dict(muted_exposure=True))
    graph = CompositorGraph.default()
    inserted = apply_effect_to_graph(graph, fragment, graph.links[0])
    assert len(inserted) == 4
    assert graph.validate() == []
    data = graph.to_dict()
    by_id = {entry["id"]: entry for entry in data["nodes"]}
    muted_id = next(node_id for node_id in inserted if by_id[node_id]["kind"] == "exposure")
    assert by_id[muted_id]["muted"] is True
    assert by_id[muted_id]["title"] == "Muted Grade"
    assert by_id[muted_id]["params"] == {"gain": 2.0}
    assert by_id[muted_id]["title"] != ""
    roundtrip = CompositorGraph.from_dict(data)
    assert roundtrip.to_dict() == data
    assert roundtrip.nodes[muted_id].muted is True
    for link in graph.links:
        out_socket = graph.output_socket(link.source, link.source_socket)
        in_socket = graph.input_socket(link.target, link.target_socket)
        assert out_socket is not None and in_socket is not None
        assert sockets_compatible(out_socket.type, in_socket.type)

    source = np.full((3, 4, 4), 0.5, dtype=np.float32)
    result = evaluate_job(graph, source)
    assert result.completed is True and not result.cancelled
    assert result.failed_nodes == frozenset()
    viewer = graph.viewer_node()
    assert result.images[viewer.id] is not None
    assert result.images[viewer.id].shape == (3, 4, 4)



# --- WP6-5: built-in effects, package loader and effect files ----------------------------------------------------
def _real_effect_nodes(fragment: EffectFragment):
    return [node for node in fragment.nodes if node.kind not in ("__effect_input__", "__effect_output__")]


def test_builtin_effects_are_deterministic_nonempty_and_fully_populated(monkeypatch, tmp_path):
    first = builtin_effects()
    assert len(first) >= 4
    second = builtin_effects()
    assert [f.name for f in first] == [f.name for f in second]
    assert [f.title for f in first] == [f.title for f in second]
    assert [f.description for f in first] == [f.description for f in second]
    assert [f.to_dict() for f in first] == [f.to_dict() for f in second]

    monkeypatch.chdir(tmp_path)
    assert [f.to_dict() for f in builtin_effects()] == [f.to_dict() for f in first]

    names = [fragment.name for fragment in first]
    titles = [fragment.title for fragment in first]
    assert all(isinstance(name, str) and name.strip() for name in names) and len(set(names)) == len(names)
    assert all(isinstance(title, str) and title.strip() for title in titles)
    assert all(isinstance(fragment.description, str) and fragment.description.strip() for fragment in first)
    for fragment in first:
        assert fragment.validate() == []
        rebuilt = EffectFragment.from_dict(fragment.to_dict())
        assert rebuilt.to_dict() == fragment.to_dict()
        real_nodes = _real_effect_nodes(fragment)
        assert real_nodes
        for node in real_nodes:
            assert node.kind in NODE_KINDS
            assert node.kind not in ("input", "viewer", "__effect_input__", "__effect_output__")

    mutated = builtin_effects()
    target = mutated[0]
    target.description = "changed"
    target.title = "changed"
    target.nodes[-1].x = 12345.0
    for node in _real_effect_nodes(target):
        node.params = {}
    fresh = builtin_effects()
    assert fresh[0].to_dict() == first[0].to_dict()

    writes: list[tuple] = []
    real_open = builtins.open
    real_write_text = Path.write_text

    def guarded_open(file, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+"):
            writes.append((str(file), mode))
        return real_open(file, mode, *args, **kwargs)

    def guarded_write_text(self, *args, **kwargs):
        writes.append((str(self), "write_text"))
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(Path, "write_text", guarded_write_text)
    loaded = builtin_effects()
    assert len(loaded) >= 4
    assert writes == []


def test_every_builtin_validates_and_applies_to_synthetic_wire_independently():
    for fragment in builtin_effects():
        graph = CompositorGraph.default()
        source, viewer = graph.input_node(), graph.viewer_node()
        original_nodes = set(graph.nodes)
        inserted = apply_effect_to_graph(graph, fragment, graph.links[0])
        assert inserted and all(node_id not in original_nodes for node_id in inserted)
        assert graph.validate() == []
        assert len(graph.nodes) == len(original_nodes) + len(inserted)
        assert not any(link.source == source.id and link.target == viewer.id for link in graph.links)
        assert any(link.source == source.id and link.target == inserted[0] for link in graph.links)
        assert any(link.source == inserted[-1] and link.target == viewer.id for link in graph.links)
        for link in graph.links:
            out_socket = graph.output_socket(link.source, link.source_socket)
            in_socket = graph.input_socket(link.target, link.target_socket)
            assert out_socket is not None and in_socket is not None
            assert sockets_compatible(out_socket.type, in_socket.type)
        assert fragment.title and fragment.description

        other_link = next(link for link in graph.links
                          if link.target == viewer.id and link.source == inserted[-1])
        second_inserted = apply_effect_to_graph(graph, fragment, other_link)
        assert graph.validate() == []
        assert len(second_inserted) == len(inserted)
        assert not set(second_inserted) & set(inserted)
        assert graph.nodes[second_inserted[0]].params is not graph.nodes[inserted[0]].params

        first_params = copy.deepcopy(graph.nodes[inserted[0]].params)
        graph.nodes[second_inserted[0]].params.clear()
        assert graph.nodes[inserted[0]].params == first_params
        assert _real_effect_nodes(fragment)[0].params == first_params


def test_builtin_loader_reads_package_data_not_cwd_and_corrupt_directory_fails_loudly(monkeypatch, tmp_path):
    expected = [fragment.to_dict() for fragment in builtin_effects()]
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    monkeypatch.chdir(unrelated)
    assert [fragment.to_dict() for fragment in builtin_effects()] == expected
    monkeypatch.chdir(tmp_path)
    assert [fragment.to_dict() for fragment in builtin_effects()] == expected

    package_files = importlib.resources.files("fractalchemy.compositor").joinpath("builtin_effects")
    package_names = sorted(entry.name for entry in package_files.iterdir()
                           if entry.name.endswith(".fxe.json"))

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError):
        _load_builtin_directory(empty)
    with pytest.raises(OSError):
        _load_builtin_directory(tmp_path / "missing-dir")

    corrupt_payloads = {
        "invalid-json": "{not json",
        "wrong-version": json.dumps({**valid_fragment_dict(), "version": 2}),
        "wrong-format": json.dumps({**valid_fragment_dict(), "format": "other-format"}),
    }
    protected = valid_fragment_dict()
    protected["nodes"][1] = {"id": "exposure-10", "kind": "input", "x": 100.0, "y": 20.0, "params": {},
                             "title": "Input", "muted": False}
    corrupt_payloads["protected-input"] = json.dumps(protected)
    for case, payload in corrupt_payloads.items():
        directory = tmp_path / case
        directory.mkdir()
        file_name = f"{case}.fxe.json"
        (directory / file_name).write_text(payload, encoding="utf-8")
        with pytest.raises(ValueError) as error:
            _load_builtin_directory(directory)
        assert file_name in str(error.value)

    copies = tmp_path / "copies"
    copies.mkdir()
    for name in package_names:
        source_file = package_files.joinpath(name)
        (copies / name).write_bytes(source_file.read_bytes())
    before_files = sorted(path.name for path in copies.iterdir())
    loaded = _load_builtin_directory(copies)
    assert [fragment.to_dict() for fragment in loaded] == expected
    assert sorted(path.name for path in copies.iterdir()) == before_files
    assert [path.name for path in sorted(copies.glob("*.fxe.json"))] == package_names


def test_effect_file_load_save_roundtrip_extension_and_strict_validation(monkeypatch, tmp_path):
    fragment = EffectFragment.from_dict(valid_fragment_dict())
    assert ensure_effect_extension("chain") == Path("chain.fxe.json")
    assert ensure_effect_extension("chain.json") == Path("chain.json.fxe.json")
    assert ensure_effect_extension("chain.fxe.json") == Path("chain.fxe.json")
    assert ensure_effect_extension(Path("dir") / "chain") == Path("dir") / "chain.fxe.json"
    assert ensure_effect_extension(Path("dir") / "chain.fxe.json") == Path("dir") / "chain.fxe.json"
    assert ensure_effect_extension("chain.FXE.JSON") == Path("chain.FXE.JSON.fxe.json")

    target = tmp_path / "saved.fxe.json"
    save_effect_file(target, fragment)
    raw = target.read_bytes()
    assert not raw.endswith(b"\n")
    assert raw == json.dumps(fragment.to_dict(), sort_keys=True, ensure_ascii=True,
                             separators=(",", ":")).encode("utf-8")
    loaded = load_effect_file(target)
    assert loaded.to_dict() == fragment.to_dict()
    assert loaded.to_dict() == valid_fragment_dict()
    second = tmp_path / "saved-again.fxe.json"
    save_effect_file(second, fragment)
    assert second.read_bytes() == raw

    missing = tmp_path / "missing.fxe.json"
    with pytest.raises(FileNotFoundError):
        load_effect_file(missing)
    directory = tmp_path / "a-directory"
    directory.mkdir()
    with pytest.raises(OSError):
        load_effect_file(directory)

    invalid_cases: dict[str, str] = {
        "malformed-json": "{broken",
        "unknown-version": json.dumps({**valid_fragment_dict(), "version": 7}),
        "unknown-format": json.dumps({**valid_fragment_dict(), "format": "unknown"}),
    }
    unknown_kind = valid_fragment_dict()
    unknown_kind["nodes"][1]["kind"] = "not-a-kind"
    invalid_cases["unknown-kind"] = json.dumps(unknown_kind)
    protected_input = valid_fragment_dict()
    protected_input["nodes"][1] = {"id": "exposure-10", "kind": "input", "x": 100.0, "y": 20.0, "params": {},
                                   "title": "", "muted": False}
    invalid_cases["protected-input"] = json.dumps(protected_input)
    protected_viewer = valid_fragment_dict()
    protected_viewer["nodes"][1] = {"id": "exposure-10", "kind": "viewer", "x": 100.0, "y": 20.0, "params": {},
                                    "title": "", "muted": False}
    invalid_cases["protected-viewer"] = json.dumps(protected_viewer)
    bad_boundary = valid_fragment_dict()
    bad_boundary["nodes"] = [node for node in bad_boundary["nodes"] if node["id"] != VIRTUAL_OUTPUT_ID]
    bad_boundary["links"] = [link for link in bad_boundary["links"] if link["target"] != VIRTUAL_OUTPUT_ID]
    invalid_cases["bad-boundary"] = json.dumps(bad_boundary)
    missing_input = valid_fragment_dict()
    missing_input["nodes"] = [node for node in missing_input["nodes"] if node["id"] != VIRTUAL_INPUT_ID]
    missing_input["links"] = [link for link in missing_input["links"] if link["source"] != VIRTUAL_INPUT_ID]
    invalid_cases["missing-virtual-input"] = json.dumps(missing_input)
    missing_output = valid_fragment_dict()
    missing_output["nodes"] = [node for node in missing_output["nodes"] if node["id"] != VIRTUAL_OUTPUT_ID]
    missing_output["links"] = [link for link in missing_output["links"] if link["target"] != VIRTUAL_OUTPUT_ID]
    invalid_cases["missing-virtual-output"] = json.dumps(missing_output)
    for case, payload in invalid_cases.items():
        bad_path = tmp_path / f"{case}.fxe.json"
        bad_path.write_text(payload, encoding="utf-8")
        with pytest.raises(ValueError) as error:
            load_effect_file(bad_path)
        assert str(bad_path) in str(error.value)

    existing = tmp_path / "existing.fxe.json"
    existing.write_bytes(b"original-bytes")
    invalid_fragment = _invalid_fragment_object("disconnected")
    with pytest.raises(ValueError):
        save_effect_file(existing, invalid_fragment)
    assert existing.read_bytes() == b"original-bytes"

    real_replace = os.replace

    def failing_replace(source, destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("fractalchemy.compositor.effects.os.replace", failing_replace)
    with pytest.raises(OSError):
        save_effect_file(existing, fragment)
    assert existing.read_bytes() == b"original-bytes"
    assert not [path for path in tmp_path.iterdir() if path.name.startswith(f".{existing.name}.")]
    monkeypatch.setattr("fractalchemy.compositor.effects.os.replace", real_replace)


def test_builtin_effect_metadata_available_for_docs_sync():
    fragments = builtin_effects()
    assert len(fragments) >= 4
    names = [fragment.name for fragment in fragments]
    titles = [fragment.title for fragment in fragments]
    assert len(set(names)) == len(names)
    assert len(set(titles)) == len(titles)
    placeholders = {"", "todo", "tbd", "placeholder", "description", "test", "none"}
    for fragment in fragments:
        assert fragment.name and fragment.title
        assert fragment.description and fragment.description.strip().lower() not in placeholders
        assert len(fragment.description.strip()) >= 16
        assert EffectFragment.from_dict(fragment.to_dict()).to_dict() == fragment.to_dict()
