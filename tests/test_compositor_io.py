"""Compositor IO contracts: embedded graph metadata and strict reader errors (WP6-2+)."""

from __future__ import annotations

import json

import numpy as np
import pytest

from fractalchemy.compositor import CompositorGraph, parse_graph_strict
from fractalchemy.compositor.io import read_embedded_graph
from fractalchemy.render.output import (FORMATS, SaveOptions, output_format, read_embedded_graph_json,
                                        read_embedded_parameters, save_image)


def _graph() -> CompositorGraph:
    graph = CompositorGraph()
    graph.title = "Café 東京 🎨"
    graph.add_node("input", 0.0, 0.0)
    read = graph.add_node("read_image", 120.5, 30.25, {"path": "Café 東京 🎨.png"})
    read.title_override = "Source title"
    exposure = graph.add_node("exposure", 220.5, 60.25, {"gain": 2.25})
    exposure.muted = True
    viewer = graph.add_node("viewer", 320.0, 90.0)
    graph.connect(read.id, exposure.id, "output", "input")
    graph.connect(exposure.id, viewer.id, "output", "input")
    graph._counter = 19
    return graph


def _graph_json(graph: CompositorGraph) -> str:
    return json.dumps(graph.to_dict(), sort_keys=True, ensure_ascii=True)


def test_recipe_only_formats_return_none_and_keep_recipe(tmp_path):
    graph_json = _graph_json(_graph())
    recipe = "Fractalchemy compositor recipe\n- Exposure: gain=2\n"
    image = np.zeros((3, 4, 4), dtype=np.uint16)
    image[..., 3] = 65535
    checked = []
    for fmt in FORMATS:
        if fmt.key in ("png", "exr", "svg") or not fmt.available:
            continue
        path = tmp_path / f"recipe-only{fmt.extension}"
        save_image(image, path, fmt, SaveOptions(depth=16, parameters=recipe, parameters_key="compositor",
                                                 graph_json=graph_json))
        assert read_embedded_graph_json(path) is None
        recovered, error = read_embedded_graph(path)
        assert recovered is None and error is not None
        assert "unsupported" in error.lower() and "recipe-only" in error.lower()
        embedded = read_embedded_parameters(path, "compositor")
        if fmt.key in ("tiff", "jpeg"):
            assert embedded == recipe
        elif embedded is not None:
            assert embedded == recipe
        checked.append(fmt.key)
    assert checked, "no recipe-only formats available to test"


def _corrupt_graph_data(kind: str) -> str:
    data = _graph().to_dict()
    if kind == "unknown-kind":
        data["nodes"][1]["kind"] = "not-a-kind"
    elif kind == "missing-endpoint":
        data["links"][0]["source"] = "missing-1"
    elif kind == "cycle":
        data["links"].append({"source": data["nodes"][2]["id"], "target": data["nodes"][1]["id"],
                              "source_socket": "output", "target_socket": "input"})
    return json.dumps(data, sort_keys=True, ensure_ascii=True)


def test_malformed_embedded_graph_json_rejected_by_strict_parser(tmp_path):
    recipe = "Fractalchemy compositor recipe\n- Exposure: gain=2\n"
    bad_payloads = ["{bad json", _corrupt_graph_data("unknown-kind"),
                    _corrupt_graph_data("missing-endpoint"), _corrupt_graph_data("cycle")]
    image = np.zeros((2, 3, 4), dtype=np.uint16)
    for key in ("png", "exr", "svg"):
        for index, bad in enumerate(bad_payloads):
            path = tmp_path / f"bad-{key}-{index}.{key}"
            save_image(image, path, output_format(key),
                       SaveOptions(depth=32 if key == "exr" else 16, parameters=recipe,
                                   parameters_key="compositor", graph_json=bad))
            raw = read_embedded_graph_json(path)
            expected = bad.replace("-", "\\u002d") if key == "svg" else bad
            assert raw == expected
            with pytest.raises(ValueError):
                parse_graph_strict(raw)
            recovered, error = read_embedded_graph(path)
            assert recovered is None and error
            assert "parse" in error.lower() or "json" in error.lower()
            assert "no embedded graph" not in error.lower()
