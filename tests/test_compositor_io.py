"""Compositor IO contracts: embedded graph metadata and strict reader errors (WP6-2+)."""

from __future__ import annotations

import json

import numpy as np
import pytest

from fractalchemy.compositor import CompositorGraph, parse_graph_strict
from fractalchemy.compositor.io import (GRAPH_FORMAT, GRAPH_FORMAT_VERSION, export_graph, import_graph,
                                        read_embedded_graph)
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


# --- WP6-3: .fcomp.json graph export/import ------------------------------------------------------------------------
def _envelope_text(data: dict) -> str:
    return json.dumps({"format": GRAPH_FORMAT, "version": GRAPH_FORMAT_VERSION, "graph": data},
                      sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _invalid_graph_data(kind: str) -> dict:
    data = _graph().to_dict()
    if kind == "unknown-kind":
        data["nodes"][2]["kind"] = "not-a-kind"
    elif kind == "bad-link":
        data["links"][0]["source"] = "missing-1"
    elif kind == "duplicate-id":
        data["nodes"][1]["id"] = data["nodes"][0]["id"]
    elif kind == "cycle":
        cycle = CompositorGraph()
        a = cycle.add_node("gamma", 0.0, 0.0)
        b = cycle.add_node("gamma", 80.0, 0.0)
        cycle.connect(a.id, b.id)
        data = cycle.to_dict()
        data["links"].append({"source": b.id, "target": a.id, "source_socket": "output", "target_socket": "input"})
    elif kind == "invalid-param":
        data["nodes"][2]["params"]["gain"] = "loud"
    elif kind == "invalid-enum":
        data["nodes"][2]["kind"] = "mirror"
        data["nodes"][2]["params"] = {"axis": "Diagonal"}
    elif kind == "invalid-colour":
        data["nodes"][2]["kind"] = "color"
        data["nodes"][2]["params"] = {"color": "not-a-colour"}
    return data


def _bad_graph_payloads():
    valid = _graph().to_dict()
    envelope = {"format": GRAPH_FORMAT, "version": GRAPH_FORMAT_VERSION, "graph": valid}
    viewer_only = CompositorGraph()
    viewer_only.add_node("viewer", 0.0, 0.0)
    return [
        pytest.param("{bad json", "json", id="invalid-json"),
        pytest.param("[]", "graph", id="json-list"),
        pytest.param("42", "graph", id="json-scalar"),
        pytest.param(json.dumps({k: v for k, v in envelope.items() if k != "format"}), "format", id="missing-key"),
        pytest.param(json.dumps({**envelope, "extra": 1}), "format", id="extra-key"),
        pytest.param(json.dumps(valid), "format", id="direct-graph-without-envelope"),
        pytest.param(json.dumps({**envelope, "format": "other"}), "format", id="wrong-format"),
        pytest.param(json.dumps({**envelope, "version": 2}), "version", id="version-2"),
        pytest.param(json.dumps({**envelope, "version": 4}), "version", id="version-4"),
        pytest.param(json.dumps({**envelope, "version": "3"}), "version", id="version-string"),
        pytest.param(json.dumps({**envelope, "version": True}), "version", id="version-bool"),
        pytest.param(json.dumps({k: v for k, v in envelope.items() if k != "version"}), "version", id="version-missing"),
        pytest.param(json.dumps({**envelope, "graph": []}), "graph", id="graph-not-object"),
        pytest.param(_envelope_text(_invalid_graph_data("unknown-kind")), "graph", id="graph-unknown-kind"),
        pytest.param(_envelope_text(_invalid_graph_data("bad-link")), "graph", id="graph-bad-link"),
        pytest.param(_envelope_text(_invalid_graph_data("duplicate-id")), "graph", id="graph-duplicate-id"),
        pytest.param(_envelope_text(_invalid_graph_data("cycle")), "graph", id="graph-cycle"),
        pytest.param(_envelope_text(_invalid_graph_data("invalid-param")), "graph", id="graph-invalid-param"),
        pytest.param(_envelope_text(_invalid_graph_data("invalid-enum")), "graph", id="graph-invalid-enum"),
        pytest.param(_envelope_text(_invalid_graph_data("invalid-colour")), "graph", id="graph-invalid-colour"),
        pytest.param(_envelope_text(viewer_only.to_dict()), "validation", id="graph-fails-validate"),
    ]


def test_export_graph_writes_deterministic_v3_envelope_and_import_roundtrips(tmp_path, monkeypatch):
    from pathlib import Path

    graph = _graph()
    path = tmp_path / "saved.fcomp.json"
    monkeypatch.setattr(Path, "exists", lambda self: (_ for _ in ()).throw(AssertionError("Path.exists touched")))
    monkeypatch.setattr("fractalchemy.compositor.images.load_image",
                        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("load_image touched")))
    export_graph(path, graph)
    text = path.read_text(encoding="utf-8")
    assert not text.endswith("\n")
    data = json.loads(text)
    assert set(data) == {"format", "version", "graph"}
    assert data["format"] == GRAPH_FORMAT == "fractalchemy-compositor-graph"
    assert data["version"] == GRAPH_FORMAT_VERSION == 3 and type(data["version"]) is int
    assert data["graph"] == graph.to_dict()
    expected = json.dumps({"format": GRAPH_FORMAT, "version": GRAPH_FORMAT_VERSION, "graph": graph.to_dict()},
                          sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    assert text == expected
    first = path.read_bytes()
    export_graph(path, graph)
    assert path.read_bytes() == first

    loaded = import_graph(path)
    assert loaded.to_dict() == graph.to_dict()

    # export does not call validate(): an unwired/inputless graph still exports
    invalid = CompositorGraph()
    invalid.add_node("viewer", 0.0, 0.0)
    invalid_path = tmp_path / "unvalidated.fcomp.json"
    export_graph(invalid_path, invalid)
    assert json.loads(invalid_path.read_text(encoding="utf-8"))["graph"] == invalid.to_dict()


@pytest.mark.parametrize(("payload", "expected"), _bad_graph_payloads())
def test_import_graph_rejects_malformed_wrong_format_version_and_invalid_graph(tmp_path, payload, expected):
    path = tmp_path / "bad.fcomp.json"
    path.write_text(payload, encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError) as info:
        import_graph(path)
    assert expected in str(info.value).lower(), str(info.value)
    assert path.read_bytes() == before


def test_export_graph_io_error_leaves_no_partial_file(tmp_path, monkeypatch):
    from fractalchemy.compositor import io as io_module

    graph = _graph()
    target = tmp_path / "existing.fcomp.json"
    target.write_bytes(b"previous")

    def fail_replace(source, destination):
        raise OSError("disk full")

    monkeypatch.setattr(io_module.os, "replace", fail_replace)
    before_names = sorted(entry.name for entry in tmp_path.iterdir())
    with pytest.raises(OSError, match="disk full"):
        export_graph(target, graph)
    assert target.read_bytes() == b"previous"
    assert sorted(entry.name for entry in tmp_path.iterdir()) == before_names
    new_target = tmp_path / "new.fcomp.json"
    with pytest.raises(OSError, match="disk full"):
        export_graph(new_target, graph)
    assert not new_target.exists()
    assert sorted(entry.name for entry in tmp_path.iterdir()) == before_names


# --- WP6-7: recover an embedded graph from a saved image (core reader) ---------------------------------------------
def test_read_embedded_graph_core_returns_graph_or_error_without_recipe_fallback(tmp_path):
    graph = _graph()                                      # unicode title, muted node, title override, counter 19
    graph_json = _graph_json(graph)
    image = np.zeros((2, 3, 4), dtype=np.uint16)
    image[..., 3] = 65535
    recipe = "Fractalchemy compositor recipe <flame>\n- Exposure: gain=2\n"

    # valid PNG / EXR / SVG round-trip the full v3 graph; the reader never modifies the file
    for key, depth in (("png", 16), ("exr", 32), ("svg", 8)):
        path = tmp_path / f"good.{key}"
        save_image(image, path, output_format(key),
                   SaveOptions(depth=depth, parameters=recipe, parameters_key="compositor", graph_json=graph_json))
        before = path.read_bytes()
        recovered, error = read_embedded_graph(path)
        assert error is None and recovered is not None
        assert recovered.to_dict() == graph.to_dict()
        assert path.read_bytes() == before

    # recipe-only PNG / SVG: recipe / <flame> metadata is never parsed or fallen back to as a graph
    for key in ("png", "svg"):
        path = tmp_path / f"recipe-only.{key}"
        save_image(image, path, output_format(key),
                   SaveOptions(depth=16, parameters=recipe, parameters_key="compositor"))
        recovered, error = read_embedded_graph(path)
        assert recovered is None and error is not None
        assert "no embedded graph" in error.lower()
        assert "gain" not in error and "<flame>" not in error and "fractalchemy" not in error.lower()

    # malformed JSON, unknown kind and a graph that parses but fails validate() all report errors
    disconnected = json.dumps({**graph.to_dict(), "links": graph.to_dict()["links"][:1]},
                              sort_keys=True, ensure_ascii=True)
    for index, bad in enumerate(("{bad json", _corrupt_graph_data("unknown-kind"), disconnected)):
        path = tmp_path / f"bad.{index}.png"
        save_image(image, path, output_format("png"), SaveOptions(depth=16, graph_json=bad))
        recovered, error = read_embedded_graph(path)
        assert recovered is None and error is not None
        assert "parse" in error.lower() or "validation" in error.lower()

    # missing files and directories report the path and the read error; unsupported formats say so
    for missing in (tmp_path / "missing.png", tmp_path / "missing.exr", tmp_path / "missing.svg"):
        recovered, error = read_embedded_graph(missing)
        assert recovered is None and error is not None
        assert str(missing) in error and "read" in error.lower()
    directory = tmp_path / "folder.png"
    directory.mkdir()
    recovered, error = read_embedded_graph(directory)
    assert recovered is None and error is not None
    assert str(directory) in error
    for suffix in (".tiff", ".jpg", ".webp", ".avif", ".bmp"):
        path = tmp_path / f"unsupported{suffix}"
        path.write_bytes(b"not really an image")
        recovered, error = read_embedded_graph(path)
        assert recovered is None and error is not None
        assert "unsupported" in error.lower() and suffix in error.lower()
