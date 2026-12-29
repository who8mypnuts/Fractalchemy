"""The compositor's Qt-free asynchronous evaluation job: snapshots, cancellation, isolation and cache.

WP5-1 pins the job/result model used by the window worker (WP5-5) and the session cache (WP5-2):
`evaluate_job` snapshots its graph and input, evaluates every reachable node at most once in
topological order with deterministic cancellation checkpoints, isolates per-node failures into the
single shared diagnostic model, and returns fresh result image copies.  Legacy `evaluate` /
`evaluate_all` remain strict.
"""

from __future__ import annotations

import dataclasses
import inspect
import re
from collections import Counter
from dataclasses import FrozenInstanceError
from importlib import import_module

import numpy as np
import pytest

from fractalchemy import config
from fractalchemy.compositor import (EVALUATION_VERSION, CacheStats, CompositorGraph, EvaluationCancelled,
                                     EvaluationDiagnostic, EvaluationError, EvaluationResult, GraphEvaluator,
                                     GraphNode, NodeCache, SocketType, Value, default_params, evaluate,
                                     evaluate_all, evaluate_job, fingerprint_node, required_inputs)
from fractalchemy.compositor import diagnostics as diagnostics_module
from fractalchemy.compositor.nodes import NODE_KINDS

evaluate_module = import_module("fractalchemy.compositor.evaluate")
cache_module = import_module("fractalchemy.compositor.cache")


def solid(rgba: tuple[float, float, float, float], size: tuple[int, int] = (4, 5)) -> np.ndarray:
    """A `(H, W, 4)` float32 image filled with one straight RGBA value."""
    height, width = size
    return np.tile(np.array(rgba, dtype=np.float32), (height, width, 1))


def _input_exposure_invert_graph(gain: float = 2.0) -> tuple[CompositorGraph, str, str, str, str]:
    graph = CompositorGraph.default()
    source = graph.input_node()
    viewer = graph.viewer_node()
    exposure = graph.add_node("exposure", 200, 150, {"gain": gain})
    invert = graph.add_node("invert", 350, 150)
    graph.connect(source.id, exposure.id)
    graph.connect(exposure.id, invert.id)
    graph.connect(invert.id, viewer.id)
    return graph, source.id, exposure.id, invert.id, viewer.id


def _counting_processors(monkeypatch) -> list[str]:
    calls: list[str] = []
    real = evaluate_module.process_node

    def counting(kind, inputs, params, context):
        calls.append(kind)
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", counting)
    return calls


def _processor_counter(monkeypatch):
    """Count processor calls while allowing a reference call to bypass the counter."""
    calls: list[str] = []
    real = evaluate_module.process_node

    def counting(kind, inputs, params, context):
        calls.append(kind)
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", counting)

    def without_counting(action):
        monkeypatch.setattr(evaluate_module, "process_node", real)
        try:
            return action()
        finally:
            monkeypatch.setattr(evaluate_module, "process_node", counting)

    return calls, without_counting


def _two_branch_graph() -> tuple[CompositorGraph, GraphNode, GraphNode, GraphNode, GraphNode, GraphNode]:
    """Input branching to exposure -> viewer A and invert -> viewer B (independent siblings)."""
    graph = CompositorGraph()
    source = graph.add_node("input", 0, 0)
    exposure = graph.add_node("exposure", 120, 0, {"gain": 2.0})
    invert = graph.add_node("invert", 120, 160)
    viewer_a = graph.add_node("viewer", 260, 0)
    viewer_b = graph.add_node("viewer", 260, 160)
    graph.connect(source.id, exposure.id)
    graph.connect(exposure.id, viewer_a.id)
    graph.connect(source.id, invert.id)
    graph.connect(invert.id, viewer_b.id)
    return graph, source, exposure, invert, viewer_a, viewer_b


def _cache_entry(fill: float, *, floats: int = 16) -> dict[str, Value]:
    """A cache output dictionary holding one float32 array of `floats` values."""
    return {"output": Value(SocketType.IMAGE, np.full((floats,), fill, dtype=np.float32))}


def _fingerprint_kwargs(**overrides) -> dict:
    base = dict(source_token="source-a", source_shape=(4, 5), frame=0, domain=(4, 5),
                version=EVALUATION_VERSION)
    base.update(overrides)
    return base


# --- job / result model ---------------------------------------------------------------------------------------
def test_evaluation_version_and_result_fields():
    assert type(EVALUATION_VERSION) is int and EVALUATION_VERSION > 0
    graph = CompositorGraph.default()
    snapshot = graph.to_dict()
    source = solid((0.25, 0.5, 0.75, 1.0))
    token = object()
    result = evaluate_job(graph, source, source_token=token)
    assert isinstance(result, EvaluationResult)
    assert result.completed is True and result.cancelled is False
    assert result.failed_nodes == frozenset() and result.diagnostics == []
    assert result.frame == 0 and result.source_token is token
    viewer_id = graph.viewer_node().id
    assert list(result.images) == [viewer_id]
    assert np.array_equal(result.images[viewer_id], source)
    assert result.graph.to_dict() == snapshot
    assert result.graph is not graph
    assert set(result.__dataclass_fields__) == {
        "images", "diagnostics", "failed_nodes", "graph", "source_token", "frame", "completed", "cancelled",
    }


def test_job_snapshot_is_isolated_from_original_graph_mutation(monkeypatch):
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 200, 150, {"gain": 2.0})
    viewer = graph.viewer_node()
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, viewer.id)
    snapshot = graph.to_dict()
    source = solid((0.25, 0.25, 0.25, 1.0))
    real = evaluate_module.process_node
    observed: list[str] = []

    def mutating(kind, inputs, params, context):
        if kind == "exposure":
            observed.append(kind)
            graph.set_param(exposure.id, "gain", 8.0)
            extra = graph.add_node("viewer", 900, 0)
            graph.connect(exposure.id, extra.id)
            source[...] = 0.75
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", mutating)
    result = evaluate_job(graph, source)
    assert observed == ["exposure"]
    assert result.cancelled is False and result.completed is True
    assert list(result.images) == [viewer.id]                     # job never saw the added viewer
    assert np.array_equal(result.images[viewer.id], solid((0.5, 0.5, 0.5, 1.0)))
    assert result.graph.to_dict() == snapshot                     # snapshot untouched by callback
    assert result.graph.nodes[exposure.id].params["gain"] == 2.0
    assert graph.nodes[exposure.id].params["gain"] == 8.0        # only the callback mutated the original
    assert len(graph.viewer_nodes()) == 2


def test_job_isolated_failure_records_diagnostic_and_failed_nodes_while_others_render(monkeypatch):
    graph = CompositorGraph.default()
    source_node = graph.input_node()
    primary = graph.viewer_node()
    secondary = graph.add_node("viewer", 700, 400)
    exposure = graph.add_node("exposure", 200, 100, {"gain": 2.0})
    invert = graph.add_node("invert", 200, 300)
    graph.connect(source_node.id, exposure.id)
    graph.connect(source_node.id, invert.id)
    graph.connect(exposure.id, primary.id)
    graph.connect(invert.id, secondary.id)
    real = evaluate_module.process_node

    def failing(kind, inputs, params, context):
        if kind == "exposure":
            raise RuntimeError("exposure boom")
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", failing)
    source = solid((0.25, 0.25, 0.25, 1.0), size=(3, 4))
    sink: list[EvaluationDiagnostic] = []
    result = evaluate_job(graph, source, diagnostics=sink)
    assert result.cancelled is False and result.completed is True
    assert result.failed_nodes == frozenset({exposure.id})
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.node_id == exposure.id and diagnostic.title == exposure.title
    assert "exposure boom" in diagnostic.message and "RuntimeError" in diagnostic.detail
    assert sink == result.diagnostics
    assert np.array_equal(result.images[secondary.id], solid((0.75, 0.75, 0.75, 1.0), size=(3, 4)))
    failed_image = result.images[primary.id]
    assert failed_image is not None and failed_image.shape == (3, 4, 4)
    assert failed_image.dtype == np.float32 and np.all(failed_image == 0.0)


def test_legacy_evaluate_and_evaluate_all_stay_strict(monkeypatch):
    failing, _source, exposure_id, _invert, _viewer = _input_exposure_invert_graph(gain=2.0)
    real = evaluate_module.process_node

    def failing_processor(kind, inputs, params, context):
        if kind == "exposure":
            raise RuntimeError("exposure boom")
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", failing_processor)
    source = solid((0.25, 0.25, 0.25, 1.0), size=(3, 4))
    with pytest.raises(EvaluationError) as direct:
        evaluate(failing, source)
    assert direct.value.diagnostic.node_id == exposure_id
    assert "Exposure" in str(direct.value)
    with pytest.raises(EvaluationError) as every:
        evaluate_all(failing, source)
    assert every.value.diagnostic.node_id == exposure_id

    monkeypatch.undo()
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 200, 150, {"gain": 2.0})
    viewer = graph.viewer_node()
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, viewer.id)
    source = solid((0.25, 0.25, 0.25, 1.0), size=(3, 4))
    job = evaluate_job(graph, source, source_path="folder", frame=3)
    single = evaluate(graph, source, "folder", 3)
    every = evaluate_all(graph, source, source_path="folder", frame=3)
    assert isinstance(single, np.ndarray) and isinstance(every, dict)
    assert np.array_equal(single, job.images[viewer.id])
    assert np.array_equal(every[viewer.id], job.images[viewer.id])

    cache_module = import_module("fractalchemy.compositor.cache")

    class NoCache:
        def __init__(self, *args, **kwargs):
            raise AssertionError("no cache may be allocated when cache is omitted")

    monkeypatch.setattr(cache_module, "NodeCache", NoCache)
    uncached = evaluate_job(graph, source)
    assert np.array_equal(uncached.images[viewer.id], single)


# --- cancellation ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("stop_at", [1, 4, 6, 8])
def test_cancellation_checked_before_node_and_before_input_pull(stop_at, monkeypatch):
    graph, _source, _exposure, _invert, _viewer = _input_exposure_invert_graph(gain=2.0)
    source = solid((0.25, 0.25, 0.25, 1.0), size=(3, 4))
    snapshot = graph.to_dict()
    token = object()
    always_false_calls: list[int] = []
    processor_calls = _counting_processors(monkeypatch)

    def never_cancel():
        always_false_calls.append(1)
        return False

    clean = evaluate_job(graph, source, cancel=never_cancel, frame=7, source_token=token)
    assert clean.completed is True and clean.cancelled is False
    assert len(always_false_calls) == 8
    assert clean.frame == 7 and clean.source_token is token
    assert processor_calls.count("exposure") == 1 and processor_calls.count("invert") == 1

    processor_calls.clear()
    cancel_calls: list[int] = []

    def cancel():
        cancel_calls.append(1)
        return len(cancel_calls) == stop_at

    result = evaluate_job(graph, source, cancel=cancel, frame=5, source_token=token)
    assert result.cancelled is True and result.completed is False
    assert result.images == {} and result.diagnostics == [] and result.failed_nodes == frozenset()
    assert len(cancel_calls) == stop_at
    assert result.graph.to_dict() == snapshot
    assert result.frame == 5 and result.source_token is token
    if stop_at <= 4:
        assert processor_calls.count("exposure") == 0
    else:
        assert processor_calls.count("exposure") == 1
    if stop_at <= 6:
        assert processor_calls.count("invert") == 0
    else:
        assert processor_calls.count("invert") == 1


def test_cancellation_exception_produces_cancelled_result(monkeypatch):
    graph, _source, _exposure, _invert, _viewer = _input_exposure_invert_graph(gain=2.0)
    source = solid((0.25, 0.25, 0.25, 1.0), size=(3, 4))
    real = evaluate_module.process_node
    processor_calls: list[str] = []

    def counting(kind, inputs, params, context):
        processor_calls.append(kind)
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", counting)
    cancel_calls: list[int] = []

    def raising_cancel():
        cancel_calls.append(1)
        if len(cancel_calls) == 2:
            raise EvaluationCancelled()
        return False

    first = evaluate_job(graph, source, cancel=raising_cancel)
    assert first.cancelled is True and first.completed is False
    assert first.images == {} and first.diagnostics == [] and first.failed_nodes == frozenset()
    assert len(cancel_calls) == 2
    assert processor_calls == []                                  # cancelled before Input ran

    def raising_processor(kind, inputs, params, context):
        processor_calls.append(kind)
        if kind == "exposure":
            raise EvaluationCancelled()
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", raising_processor)
    second = evaluate_job(graph, source)
    assert second.cancelled is True and second.completed is False
    assert second.images == {} and second.diagnostics == [] and second.failed_nodes == frozenset()
    assert processor_calls == ["exposure"]                        # invert never ran


# --- sharing, unwired and isolation ----------------------------------------------------------------------------
def test_shared_upstream_computed_at_most_once_across_viewers(monkeypatch):
    graph = CompositorGraph.default()
    source_node = graph.input_node()
    primary = graph.viewer_node()
    secondary = graph.add_node("viewer", 700, 400)
    exposure = graph.add_node("exposure", 200, 150, {"gain": 2.0})
    invert = graph.add_node("invert", 350, 150)
    graph.connect(source_node.id, exposure.id)
    graph.connect(exposure.id, primary.id)
    graph.connect(exposure.id, invert.id)
    graph.connect(invert.id, secondary.id)
    calls = _counting_processors(monkeypatch)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))
    result = evaluate_job(graph, source)
    assert result.completed is True and result.cancelled is False and result.diagnostics == []
    assert result.images[primary.id] is not None and result.images[secondary.id] is not None
    assert np.array_equal(result.images[primary.id], solid((0.4, 0.4, 0.4, 1.0), size=(3, 4)))
    assert np.array_equal(result.images[secondary.id], solid((0.6, 0.6, 0.6, 1.0), size=(3, 4)))
    assert calls.count("exposure") == 1 and calls.count("invert") == 1
    assert max(Counter(calls).values()) == 1


def test_shared_upstream_memoized_once_when_downstream_branch_fails_or_is_muted(monkeypatch):
    graph = CompositorGraph.default()
    source_node = graph.input_node()
    primary = graph.viewer_node()
    secondary = graph.add_node("viewer", 700, 400)
    exposure = graph.add_node("exposure", 200, 150, {"gain": 2.0})
    failing = graph.add_node("invert", 350, 150)
    graph.connect(source_node.id, exposure.id)
    graph.connect(exposure.id, primary.id)
    graph.connect(exposure.id, failing.id)
    graph.connect(failing.id, secondary.id)
    real = evaluate_module.process_node
    calls: list[str] = []

    def failing_invert(kind, inputs, params, context):
        calls.append(kind)
        if kind == "invert":
            raise RuntimeError("invert boom")
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", failing_invert)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))
    result = evaluate_job(graph, source)
    assert result.completed is True and result.cancelled is False
    assert calls.count("exposure") == 1 and calls.count("invert") == 1
    assert result.failed_nodes == frozenset({failing.id})
    assert len(result.diagnostics) == 1 and result.diagnostics[0].node_id == failing.id
    assert np.array_equal(result.images[primary.id], solid((0.4, 0.4, 0.4, 1.0), size=(3, 4)))
    assert np.all(result.images[secondary.id] == 0.0)
    assert result.images[secondary.id].shape == (3, 4, 4)


def test_unwired_viewer_and_empty_graph_are_safe():
    source = solid((0.25, 0.25, 0.25, 1.0), size=(3, 4))
    graph = CompositorGraph.default()
    wired = graph.viewer_node()
    unwired = graph.add_node("viewer", 700, 400)
    result = evaluate_job(graph, source)
    assert result.images[unwired.id] is None
    assert np.array_equal(result.images[wired.id], source)
    assert result.diagnostics == [] and result.failed_nodes == frozenset()
    assert result.completed is True and result.cancelled is False

    input_only = CompositorGraph()
    input_only.add_node("input", 0, 0)
    for bare in (input_only, CompositorGraph()):
        empty = evaluate_job(bare, source)
        assert empty.images == {} and empty.diagnostics == []
        assert empty.completed is True and empty.cancelled is False
        assert empty.failed_nodes == frozenset()


# --- cache copy separation and diagnostic identity -------------------------------------------------------------
def test_result_arrays_are_copy_isolated_from_cache_and_future_jobs():
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    exposure = graph.add_node("exposure", 200, 150, {"gain": 2.0})
    viewer = graph.viewer_node()
    graph.connect(input_node.id, exposure.id)
    graph.connect(exposure.id, viewer.id)
    shape = (4, 5)
    source = solid((0.25, 0.25, 0.25, 1.0), size=shape)
    expected = solid((0.5, 0.5, 0.5, 1.0), size=shape)
    cache = NodeCache(8 * 1024 * 1024)
    token = "source-a"
    first = evaluate_job(graph, source, cache=cache, source_token=token)
    assert np.array_equal(first.images[viewer.id], expected)
    assert cache.stats().entries > 0 and cache.stats().bytes > 0

    first.images[viewer.id][...] = 0.0
    source[...] = 0.9
    second = evaluate_job(graph, source, cache=cache, source_token=token)
    assert second.completed is True and second.cancelled is False
    assert np.array_equal(second.images[viewer.id], expected)
    assert second.images[viewer.id] is not first.images[viewer.id]

    input_fp = fingerprint_node(input_node, {}, source_token=token, source_shape=shape,
                                frame=0, domain=shape, version=EVALUATION_VERSION)
    exposure_fp = fingerprint_node(exposure, {"input": input_fp}, source_token=token, source_shape=shape,
                                   frame=0, domain=shape, version=EVALUATION_VERSION)
    cached = cache.get(exposure_fp)
    assert cached is not None and "output" in cached
    assert second.images[viewer.id] is not cached["output"].array
    cached["output"].array[...] = 0.0
    again = cache.get(exposure_fp)
    assert again is not None and np.array_equal(again["output"].array, expected)


def test_job_returns_typed_diagnostic_identity(monkeypatch):
    graph = CompositorGraph.default()
    exposure = graph.add_node("exposure", 200, 150, {"gain": 2.0})
    viewer = graph.viewer_node()
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, viewer.id)
    real = evaluate_module.process_node

    def failing(kind, inputs, params, context):
        if kind == "exposure":
            raise RuntimeError("boom")
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", failing)
    result = evaluate_job(graph, solid((0.25, 0.25, 0.25, 1.0)))
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert type(diagnostic) is diagnostics_module.EvaluationDiagnostic
    assert isinstance(diagnostic, EvaluationDiagnostic)
    assert "class EvaluationDiagnostic" not in inspect.getsource(evaluate_module)
    assert evaluate_module.EvaluationDiagnostic is diagnostics_module.EvaluationDiagnostic


# --- WP5-2: bounded session cache and canonical fingerprints ---------------------------------------------
def test_fingerprint_canonical_key_order_and_absent_inputs():
    first = GraphNode("exposure-1", "exposure", 0, 0, {"gain": 2.0, "colour": "#ffffff"})
    second = GraphNode("exposure-2", "exposure", 6, 9, {"colour": "#ffffff", "gain": 2.0})
    kwargs = _fingerprint_kwargs()
    digest = fingerprint_node(first, {"input": "upstream"}, **kwargs)
    assert digest == fingerprint_node(second, {"input": "upstream"}, **kwargs)
    assert digest == fingerprint_node(first, {"input": "upstream"}, **kwargs)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)

    changed = GraphNode("exposure-1", "exposure", 0, 0, {"gain": 2.5, "colour": "#ffffff"})
    assert fingerprint_node(changed, {"input": "upstream"}, **kwargs) != digest
    true_param = GraphNode("exposure-bool", "exposure", params={"gain": True})
    int_param = GraphNode("exposure-bool", "exposure", params={"gain": 1})
    assert (fingerprint_node(true_param, {"input": "upstream"}, **kwargs)
            != fingerprint_node(int_param, {"input": "upstream"}, **kwargs))

    absent = fingerprint_node(first, {}, **kwargs)
    explicit_none = fingerprint_node(first, {"input": None}, **kwargs)
    empty = fingerprint_node(first, {"input": ""}, **kwargs)
    supplied = fingerprint_node(first, {"input": "abc"}, **kwargs)
    assert len({absent, explicit_none, empty, supplied}) == 3      # absent and None share the sentinel
    assert absent != supplied and empty != supplied

    mix = GraphNode("mix-1", "mix", params=default_params("mix"))
    ab = fingerprint_node(mix, {"fg": "fp-fg", "bg": "fp-bg"}, **kwargs)
    ba = fingerprint_node(mix, {"fg": "fp-bg", "bg": "fp-fg"}, **kwargs)
    assert ab != ba
    assert re.fullmatch(r"[0-9a-f]{64}", ab)


def test_fingerprint_changes_for_source_frame_shape_domain_muted_and_version():
    node = GraphNode("exposure-1", "exposure", params={"gain": 2.0})
    inputs = {"input": "upstream"}
    kwargs = _fingerprint_kwargs()
    base = fingerprint_node(node, inputs, **kwargs)

    def digest(node_obj=node, input_map=inputs, **changes):
        merged = dict(kwargs)
        merged.update(changes)
        return fingerprint_node(node_obj, input_map, **merged)

    assert digest() == base
    assert digest(input_map={"input": "other"}) != base
    assert digest(input_map={"input": "upstream", "unrelated": "extra"}) == base
    assert digest(source_token="source-b") != base
    assert digest(source_shape=(4, 6)) != base
    assert digest(frame=1) != base
    assert digest(domain=None) != base
    assert digest(domain=(5, 4)) != base
    assert digest(version=EVALUATION_VERSION + 1) != base

    muted = GraphNode("exposure-1", "exposure", params={"gain": 2.0})
    muted.muted = True
    assert fingerprint_node(muted, inputs, **kwargs) != base


def test_fingerprint_handles_odd_params_deterministically():
    params_one = {
        "gain": 1.5,
        "colour": "#ff8800",
        "title": "Café ☕ 色",
        "nested": {"b": [1, 2, {"y": True, "x": None}], "a": "unicode"},
        "position": (1, "two", 3.5),
        "flag": False,
        "list": ["x", 2.0],
    }
    params_two = {
        "list": ["x", 2.0],
        "flag": False,
        "position": (1, "two", 3.5),
        "nested": {"a": "unicode", "b": [1, 2, {"x": None, "y": True}]},
        "title": "Café ☕ 色",
        "colour": "#ff8800",
        "gain": 1.5,
    }
    first = GraphNode("odd-1", "exposure", params=params_one)
    second = GraphNode("odd-2", "exposure", params=params_two)
    kwargs = _fingerprint_kwargs(source_shape=(2, 3), domain=(2, 3))
    digest_one = fingerprint_node(first, {}, **kwargs)
    assert digest_one == fingerprint_node(second, {}, **kwargs)
    assert digest_one == fingerprint_node(first, {}, **kwargs)
    assert re.fullmatch(r"[0-9a-f]{64}", digest_one)

    token_digests = {
        fingerprint_node(first, {}, source_token=token, source_shape=(2, 3), frame=0, domain=(2, 3))
        for token in ("a", 1, ("a", 1))
    }
    assert len(token_digests) == 3
    tuple_a = fingerprint_node(first, {}, source_token=("a", 1), source_shape=(2, 3), frame=0, domain=(2, 3))
    tuple_b = fingerprint_node(second, {}, source_token=("a", 1), source_shape=(2, 3), frame=0, domain=(2, 3))
    assert tuple_a == tuple_b

    class StableToken:
        def __repr__(self):
            return "StableToken(42)"

    left = fingerprint_node(first, {}, source_token=StableToken(), source_shape=(2, 3), frame=0, domain=(2, 3))
    right = fingerprint_node(first, {}, source_token=StableToken(), source_shape=(2, 3), frame=0, domain=(2, 3))
    assert left == right


def test_cache_put_get_lru_byte_bound_and_copy_isolation():
    entry_size = 16 * np.dtype(np.float32).itemsize                     # 16 float32 values
    limit = 2 * entry_size
    cache = NodeCache(limit)
    a = _cache_entry(1.0)
    b = _cache_entry(2.0)
    cache.put("A", a)
    cache.put("B", b)
    stats = cache.stats()
    assert isinstance(stats, CacheStats) and dataclasses.is_dataclass(stats)
    assert [field.name for field in dataclasses.fields(CacheStats)] == ["entries", "bytes", "limit_bytes"]
    assert (stats.entries, stats.bytes, stats.limit_bytes) == (2, limit, limit)
    with pytest.raises(FrozenInstanceError):
        stats.entries = 3

    # A hit refreshes A; mutating geometries passed in or returned never touches the cached copy.
    got_a = cache.get("A")
    assert got_a is not None and np.array_equal(got_a["output"].array, _cache_entry(1.0)["output"].array)
    got_a["output"].array[...] = 99.0
    got_a["extra"] = Value(SocketType.IMAGE, np.zeros((1, 1, 4), dtype=np.float32))
    a["output"].array[...] = -5.0
    a.clear()
    fresh = cache.get("A")
    assert fresh is not None and list(fresh) == ["output"]
    assert np.array_equal(fresh["output"].array, _cache_entry(1.0)["output"].array)

    cache.put("C", _cache_entry(3.0))
    assert cache.stats().entries == 2 and cache.stats().bytes == limit
    assert cache.get("B") is None                                       # LRU evicted after A was touched
    assert cache.get("A") is not None and cache.get("C") is not None
    before_miss = cache.stats()
    assert cache.get("missing") is None
    assert cache.stats() == before_miss

    # A successful put also refreshes recency.
    cache.clear()
    assert cache.stats() == CacheStats(0, 0, limit)
    assert cache.get("A") is None and cache.get("C") is None
    cache.put("A", _cache_entry(1.0))
    cache.put("B", _cache_entry(2.0))
    cache.put("A", _cache_entry(4.0))
    cache.put("C", _cache_entry(3.0))
    assert cache.get("B") is None
    assert np.all(cache.get("A")["output"].array == 4.0)
    assert np.all(cache.get("C")["output"].array == 3.0)

    # No module-global state: independent cache instances never share entries.
    other = NodeCache(limit)
    cache.clear()
    other.put("X", _cache_entry(5.0))
    assert cache.stats().entries == 0 and other.stats().entries == 1


def test_cache_oversized_item_and_limit_edge_cases():
    with pytest.raises(ValueError):
        NodeCache(-1)

    zero = NodeCache(0)
    zero.put("A", _cache_entry(1.0))
    zero.put("empty", {})
    assert zero.stats() == CacheStats(0, 0, 0)
    assert zero.get("A") is None

    entry_size = 16 * 4
    cache = NodeCache(2 * entry_size)
    cache.put("A", _cache_entry(1.0))
    cache.put("B", _cache_entry(2.0))
    before = cache.stats()
    cache.put("huge", _cache_entry(9.0, floats=33))                    # 132 bytes > 128-byte limit
    assert cache.stats() == before
    assert cache.get("A") is not None and cache.get("B") is not None and cache.get("huge") is None

    big = _cache_entry(7.0, floats=32)                                 # exactly the 128-byte limit
    cache.put("exact", big)
    assert cache.stats() == CacheStats(1, 2 * entry_size, 2 * entry_size)
    assert cache.get("A") is None and cache.get("B") is None
    exact = cache.get("exact")
    assert exact is not None and np.all(exact["output"].array == 7.0)

    tiny = NodeCache(4)
    tiny.put("scalar", {"colour": Value(SocketType.COLOR, np.array([1.0], dtype=np.float32))})
    assert tiny.stats() == CacheStats(1, 4, 4)
    pair = NodeCache(8)
    pair.put("two", {"a": Value(SocketType.COLOR, np.ones(1, dtype=np.float32)),
                     "b": Value(SocketType.COLOR, np.ones(1, dtype=np.float32))})
    assert pair.stats().bytes == 8

    budget = NodeCache(config.COMPOSITOR_CACHE_BYTES)
    assert budget.stats() == CacheStats(0, 0, config.COMPOSITOR_CACHE_BYTES)


def test_cache_reuses_unaffected_branch_across_jobs(monkeypatch):
    graph, _source_player, exposure, invert, viewer_a, viewer_b = _two_branch_graph()
    calls, without_counting = _processor_counter(monkeypatch)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))
    token = "reuse-source"
    cache = NodeCache(8 * 1024 * 1024)

    job1 = evaluate_job(graph, source, cache=cache, source_token=token)
    assert Counter(calls)["exposure"] == 1 and Counter(calls)["invert"] == 1
    reference1 = without_counting(lambda: evaluate_job(graph, source, source_token=token))
    assert np.allclose(job1.images[viewer_a.id], reference1.images[viewer_a.id], atol=1e-6, rtol=0)
    assert np.allclose(job1.images[viewer_b.id], reference1.images[viewer_b.id], atol=1e-6, rtol=0)
    viewer_a_expected = job1.images[viewer_a.id].copy()
    first_b = job1.images[viewer_b.id].copy()

    assert graph.set_param(invert.id, "channels", "Alpha")
    job2 = evaluate_job(graph, source, cache=cache, source_token=token)
    assert Counter(calls)["exposure"] == 1                 # unaffected sibling reused from cache
    assert Counter(calls)["invert"] == 2                   # changed node recomputed
    reference2 = without_counting(lambda: evaluate_job(graph, source, source_token=token))
    assert np.array_equal(job2.images[viewer_a.id], viewer_a_expected)
    assert np.allclose(job2.images[viewer_a.id], reference2.images[viewer_a.id], atol=1e-6, rtol=0)
    assert np.allclose(job2.images[viewer_b.id], reference2.images[viewer_b.id], atol=1e-6, rtol=0)
    assert not np.array_equal(job2.images[viewer_b.id], first_b)

    assert graph.set_param(exposure.id, "gain", 3.0)
    job3 = evaluate_job(graph, source, cache=cache, source_token=token)
    assert Counter(calls)["exposure"] == 2                 # changed branch recomputes
    assert Counter(calls)["invert"] == 2                   # invert branch stays cached
    reference3 = without_counting(lambda: evaluate_job(graph, source, source_token=token))
    assert np.allclose(job3.images[viewer_a.id], reference3.images[viewer_a.id], atol=1e-6, rtol=0)
    assert np.allclose(job3.images[viewer_b.id], reference3.images[viewer_b.id], atol=1e-6, rtol=0)
    assert np.allclose(job3.images[viewer_a.id], solid((0.6, 0.6, 0.6, 1.0), size=(3, 4)), atol=1e-6, rtol=0)
    assert cache.stats().bytes <= cache.stats().limit_bytes


@pytest.mark.parametrize("mutation", ["frame", "source_shape", "domain", "muted", "source_token"])
def test_cache_invalidation_on_frame_domain_shape_muted_source_token(mutation, monkeypatch):
    calls, without_counting = _processor_counter(monkeypatch)
    cache = NodeCache(8 * 1024 * 1024)
    token = "invalidation-source"
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))

    if mutation == "frame":
        graph = CompositorGraph()
        inp = graph.add_node("input", 0, 0)
        invert = graph.add_node("invert", 120, 160)
        viewer_b = graph.add_node("viewer", 260, 160)
        time = graph.add_node("time", 0, 0)
        ramp = graph.add_node("color_ramp", 120, 0)
        viewer_a = graph.add_node("viewer", 260, 0)
        graph.connect(inp.id, invert.id)
        graph.connect(invert.id, viewer_b.id)
        graph.connect(time.id, ramp.id, "output", "input")
        graph.connect(ramp.id, viewer_a.id)
        first = evaluate_job(graph, source, frame=0, cache=cache, source_token=token)
        assert Counter(calls)["time"] == 1 and Counter(calls)["color_ramp"] == 1
        before = Counter(calls)
        second = evaluate_job(graph, source, frame=2, cache=cache, source_token=token)
        after = Counter(calls)
        assert after["time"] == before["time"] + 1 and after["color_ramp"] == before["color_ramp"] + 1
        assert not np.array_equal(second.images[viewer_a.id], first.images[viewer_a.id])
        reference = without_counting(lambda: evaluate_job(graph, source, frame=2, source_token=token))
        assert np.array_equal(second.images[viewer_a.id], reference.images[viewer_a.id])
        assert np.array_equal(second.images[viewer_b.id], reference.images[viewer_b.id])
    elif mutation == "source_shape":
        graph, _inp, exposure, invert, viewer_a, viewer_b = _two_branch_graph()
        first = evaluate_job(graph, source, cache=cache, source_token=token)
        assert Counter(calls)["exposure"] == 1 and Counter(calls)["invert"] == 1
        changed_source = solid((0.2, 0.2, 0.2, 1.0), size=(4, 5))
        before = Counter(calls)
        second = evaluate_job(graph, changed_source, cache=cache, source_token=token)
        after = Counter(calls)
        assert after["exposure"] == before["exposure"] + 1
        assert after["invert"] == before["invert"] + 1      # context shape is part of every key
        assert second.images[viewer_a.id].shape == (4, 5, 4)
        assert second.images[viewer_a.id].shape != first.images[viewer_a.id].shape
        reference = without_counting(lambda: evaluate_job(graph, changed_source, source_token=token))
        assert np.array_equal(second.images[viewer_a.id], reference.images[viewer_a.id])
        assert np.array_equal(second.images[viewer_b.id], reference.images[viewer_b.id])
    elif mutation == "domain":
        graph = CompositorGraph()
        inp = graph.add_node("input", 0, 0)
        crop = graph.add_node("crop", 120, 0, {"x": 0.0, "y": 0.0, "width": 0.5, "height": 0.5})
        exposure = graph.add_node("exposure", 240, 0, {"gain": 2.0})
        viewer_a = graph.add_node("viewer", 360, 0)
        invert = graph.add_node("invert", 120, 160)
        viewer_b = graph.add_node("viewer", 260, 160)
        graph.connect(inp.id, crop.id)
        graph.connect(crop.id, exposure.id)
        graph.connect(exposure.id, viewer_a.id)
        graph.connect(inp.id, invert.id)
        graph.connect(invert.id, viewer_b.id)
        domain_source = solid((0.2, 0.2, 0.2, 1.0), size=(4, 6))
        first = evaluate_job(graph, domain_source, cache=cache, source_token=token)
        assert (Counter(calls)["crop"], Counter(calls)["exposure"], Counter(calls)["invert"]) == (1, 1, 1)
        assert first.images[viewer_a.id].shape == (2, 3, 4)
        assert graph.set_param(crop.id, "width", 0.75) and graph.set_param(crop.id, "height", 1.0)
        before = Counter(calls)
        second = evaluate_job(graph, domain_source, cache=cache, source_token=token)
        after = Counter(calls)
        assert after["crop"] == before["crop"] + 1
        assert after["exposure"] == before["exposure"] + 1
        assert after["invert"] == before["invert"]             # unrelated sibling branch was reused
        assert second.images[viewer_a.id].shape == (4, 4, 4)
        assert second.images[viewer_a.id].shape != first.images[viewer_a.id].shape
        assert np.allclose(second.images[viewer_a.id], solid((0.4, 0.4, 0.4, 1.0), size=(4, 4)),
                           atol=1e-6, rtol=0)
        reference = without_counting(lambda: evaluate_job(graph, domain_source, source_token=token))
        assert np.allclose(second.images[viewer_a.id], reference.images[viewer_a.id], atol=1e-6, rtol=0)
        assert np.allclose(second.images[viewer_b.id], reference.images[viewer_b.id], atol=1e-6, rtol=0)
    elif mutation == "muted":
        graph, _inp, exposure, invert, viewer_a, viewer_b = _two_branch_graph()

        def run_branches():
            evaluator = GraphEvaluator(graph, source, source_token=token, cache=cache)
            return evaluator.viewer_image(viewer_a.id), evaluator.viewer_image(viewer_b.id)

        first_a, first_b = run_branches()
        assert Counter(calls)["exposure"] == 1 and Counter(calls)["invert"] == 1
        before = Counter(calls)
        exposure.muted = True
        second_a, second_b = run_branches()
        after = Counter(calls)
        assert after["exposure"] == before["exposure"] + 1      # muted toggles its fingerprint
        assert after["invert"] == before["invert"]              # unrelated sibling branch reused
        assert np.array_equal(second_a, first_a)                # bypass semantics land in WP5-4
        assert np.array_equal(second_b, first_b)
        assert np.allclose(second_a, solid((0.4, 0.4, 0.4, 1.0), size=(3, 4)), atol=1e-6, rtol=0)
    else:                                                      # source_token change
        graph, _inp, exposure, invert, viewer_a, viewer_b = _two_branch_graph()
        first = evaluate_job(graph, source, cache=cache, source_token=token)
        assert Counter(calls)["exposure"] == 1 and Counter(calls)["invert"] == 1
        replacement = solid((0.5, 0.5, 0.5, 1.0), size=(3, 4))
        before = Counter(calls)
        second = evaluate_job(graph, replacement, cache=cache, source_token=token + "-new")
        after = Counter(calls)
        assert after["exposure"] == before["exposure"] + 1
        assert after["invert"] == before["invert"] + 1
        assert np.allclose(second.images[viewer_a.id], solid((1.0, 1.0, 1.0, 1.0), size=(3, 4)),
                           atol=1e-6, rtol=0)
        assert not np.array_equal(second.images[viewer_a.id], first.images[viewer_a.id])
        reference = without_counting(
            lambda: evaluate_job(graph, replacement, source_token=token + "-new"))
        assert np.allclose(second.images[viewer_a.id], reference.images[viewer_a.id], atol=1e-6, rtol=0)
        assert np.allclose(second.images[viewer_b.id], reference.images[viewer_b.id], atol=1e-6, rtol=0)


def test_source_token_identity_not_pixel_hash(monkeypatch):
    graph, _inp, _exposure, _invert, viewer_a, _viewer_b = _two_branch_graph()
    calls, without_counting = _processor_counter(monkeypatch)
    cache = NodeCache(8 * 1024 * 1024)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))

    first = evaluate_job(graph, source, cache=cache, source_token="token-a")
    assert Counter(calls)["exposure"] == 1
    entries_after_first = cache.stats().entries
    assert entries_after_first == 3                            # input, exposure and invert are cached
    second = evaluate_job(graph, source.copy(), cache=cache, source_token="token-b")
    assert Counter(calls)["exposure"] == 2
    assert cache.stats().entries == 2 * entries_after_first    # identical pixels, distinct token: no sharing
    assert np.array_equal(second.images[viewer_a.id], first.images[viewer_a.id])

    # Same token and shape uses cached results even after pixels are replaced externally: reload must mint a token.
    source[..., :3] = 0.9
    stale_but_expected = evaluate_job(graph, source, cache=cache, source_token="token-b")
    assert Counter(calls)["exposure"] == 2
    assert np.allclose(stale_but_expected.images[viewer_a.id], first.images[viewer_a.id], atol=1e-6, rtol=0)

    # Every supported token representation works and distinct tokens never share entries.
    int_job = evaluate_job(graph, source, cache=cache, source_token=7)
    assert Counter(calls)["exposure"] == 3
    assert int_job.source_token == 7
    tuple_job = evaluate_job(graph, source, cache=cache, source_token=("token", 7))
    assert Counter(calls)["exposure"] == 4
    assert tuple_job.source_token == ("token", 7)
    assert np.allclose(int_job.images[viewer_a.id], tuple_job.images[viewer_a.id], atol=1e-6, rtol=0)
    assert np.allclose(int_job.images[viewer_a.id], solid((1.8, 1.8, 1.8, 1.0), size=(3, 4)),
                       atol=1e-6, rtol=0)
    repeated = evaluate_job(graph, source, cache=cache, source_token=("token", 7))
    assert Counter(calls)["exposure"] == 4                     # tuple token cache hit
    assert np.array_equal(repeated.images[viewer_a.id], tuple_job.images[viewer_a.id])
    assert entries_after_first == 3
    reference = without_counting(
        lambda: evaluate_job(graph, source, source_token=("token", 7)))
    assert np.allclose(repeated.images[viewer_a.id], reference.images[viewer_a.id], atol=1e-6, rtol=0)


def test_disabled_cache_path_matches_uncached_results(monkeypatch):
    graph = CompositorGraph()
    inp = graph.add_node("input", 0, 0)
    exposure = graph.add_node("exposure", 120, 0, {"gain": 2.0})
    invert = graph.add_node("invert", 240, 0)
    viewer_a = graph.add_node("viewer", 360, 0)
    viewer_b = graph.add_node("viewer", 240, 160)
    graph.connect(inp.id, exposure.id)
    graph.connect(exposure.id, invert.id)
    graph.connect(exposure.id, viewer_a.id)
    graph.connect(invert.id, viewer_b.id)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))
    calls, _without_counting = _processor_counter(monkeypatch)

    uncached = evaluate_job(graph, source, cache=None)
    assert Counter(calls) == Counter({"exposure": 1, "invert": 1})
    assert uncached.completed is True and uncached.cancelled is False

    calls.clear()
    cache = NodeCache(8 * 1024 * 1024)
    cached = evaluate_job(graph, source, cache=cache, source_token="equivalence")
    assert Counter(calls) == Counter({"exposure": 1, "invert": 1})   # shared upstream once per job
    assert list(cached.images) == list(uncached.images)
    for viewer_id, image in uncached.images.items():
        assert np.array_equal(cached.images[viewer_id], image)
    assert cached.diagnostics == uncached.diagnostics
    assert cached.failed_nodes == uncached.failed_nodes
    assert cached.completed is uncached.completed and cached.cancelled is uncached.cancelled
    assert np.allclose(cached.images[viewer_a.id], solid((0.4, 0.4, 0.4, 1.0), size=(3, 4)),
                       atol=1e-6, rtol=0)
    assert np.allclose(cached.images[viewer_b.id], solid((0.6, 0.6, 0.6, 1.0), size=(3, 4)),
                       atol=1e-6, rtol=0)

    class NoCacheAllocation:
        def __init__(self, *args, **kwargs):
            raise AssertionError("cache=None must not allocate a NodeCache")

    monkeypatch.setattr(cache_module, "NodeCache", NoCacheAllocation)
    calls.clear()
    second_uncached = evaluate_job(graph, source, cache=None)
    assert Counter(calls) == Counter({"exposure": 1, "invert": 1})   # per-job memoisation only, no cross-job cache
    assert np.array_equal(second_uncached.images[viewer_a.id], uncached.images[viewer_a.id])
    assert np.array_equal(second_uncached.images[viewer_b.id], uncached.images[viewer_b.id])
    assert np.array_equal(evaluate(graph, source), second_uncached.images[viewer_a.id])
    every = evaluate_all(graph, source)
    assert np.array_equal(every[viewer_a.id], second_uncached.images[viewer_a.id])
    assert np.array_equal(every[viewer_b.id], second_uncached.images[viewer_b.id])


# --- WP5-3: parameter-aware lazy Switch evaluation and validation --------------------------------------------
def test_lazy_switch_evaluates_only_selected_branch(monkeypatch):
    graph = CompositorGraph()
    source_node = graph.add_node("input", 0, 0)
    branch_a = graph.add_node("exposure", 120, 0, {"gain": 2.0})
    branch_b = graph.add_node("invert", 120, 160)
    switch = graph.add_node("switch", 260, 0, {"index": 2})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(source_node.id, branch_a.id)
    graph.connect(branch_a.id, switch.id, "output", "input1")
    graph.connect(source_node.id, branch_b.id)
    graph.connect(branch_b.id, switch.id, "output", "input2")
    graph.connect(switch.id, viewer.id)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))
    expected_a = solid((0.4, 0.4, 0.4, 1.0), size=(3, 4))
    expected_b = solid((0.8, 0.8, 0.8, 1.0), size=(3, 4))

    real = evaluate_module.process_node
    calls: list[str] = []
    forbidden: set[str] = {"exposure"}

    def guarded(kind, inputs, params, context):
        calls.append(kind)
        if kind in forbidden:
            raise AssertionError(f"unselected branch processor {kind!r} was evaluated")
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", guarded)
    strict_image = evaluate(graph, source)
    assert np.allclose(strict_image, expected_b, atol=1e-6, rtol=0)
    assert Counter(calls) == Counter({"invert": 1, "switch": 1})
    assert calls.count("exposure") == 0

    calls.clear()
    every = evaluate_all(graph, source)
    assert np.allclose(every[viewer.id], expected_b, atol=1e-6, rtol=0)
    assert Counter(calls) == Counter({"invert": 1, "switch": 1})

    calls.clear()
    job = evaluate_job(graph, source)
    assert job.completed is True and job.cancelled is False and job.diagnostics == []
    assert np.allclose(job.images[viewer.id], expected_b, atol=1e-6, rtol=0)
    assert Counter(calls) == Counter({"invert": 1, "switch": 1})
    assert calls.count("exposure") == 0

    assert graph.set_param(switch.id, "index", 1)
    forbidden.clear()
    forbidden.add("invert")
    calls.clear()
    switched_job = evaluate_job(graph, source)
    assert switched_job.completed is True and switched_job.diagnostics == []
    assert np.allclose(switched_job.images[viewer.id], expected_a, atol=1e-6, rtol=0)
    assert Counter(calls) == Counter({"exposure": 1, "switch": 1})
    assert calls.count("invert") == 0
    assert not np.allclose(switched_job.images[viewer.id], job.images[viewer.id])

    calls.clear()
    strict_switched = evaluate(graph, source)
    assert np.allclose(strict_switched, expected_a, atol=1e-6, rtol=0)
    assert Counter(calls) == Counter({"exposure": 1, "switch": 1})
    assert calls.count("invert") == 0


def test_switch_missing_selected_socket_no_fallback_strict_and_isolated():
    source = solid((0.9, 0.1, 0.2, 1.0), size=(3, 4))
    graph = CompositorGraph()
    input_node = graph.add_node("input", 0, 0)
    switch = graph.add_node("switch", 200, 0, {"index": 2})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(input_node.id, switch.id, "output", "input1")
    graph.connect(switch.id, viewer.id)
    problems = graph.validate()
    assert len(problems) == 1
    assert "input2" in problems[0]
    assert switch.title in problems[0] or switch.id in problems[0]

    for runner in (evaluate, evaluate_all):
        with pytest.raises(EvaluationError) as caught:
            runner(graph, source)
        diagnostic = caught.value.diagnostic
        assert diagnostic.kind == "missing_input"
        assert diagnostic.severity == "error"
        assert diagnostic.fatal is False
        assert diagnostic.node_id == switch.id
        assert "input2" in diagnostic.message

    result = evaluate_job(graph, source)
    assert result.completed is True and result.cancelled is False
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.kind == "missing_input"
    assert diagnostic.severity == "error"
    assert diagnostic.fatal is False
    assert diagnostic.node_id == switch.id
    assert switch.title in diagnostic.title or diagnostic.title == switch.title
    assert "input2" in diagnostic.message
    assert result.failed_nodes == frozenset({switch.id})
    image = result.images[viewer.id]
    assert image.shape == (3, 4, 4) and image.dtype == np.float32
    assert np.array_equal(image, np.zeros((3, 4, 4), dtype=np.float32))

    data_graph = CompositorGraph()
    data_graph.add_node("input", 0, 0)
    value = data_graph.add_node("value", 0, 100, {"value": 0.75})
    switch_data = data_graph.add_node("switch_data", 200, 100, {"index": 2})
    ramp = data_graph.add_node("color_ramp", 400, 100)
    data_viewer = data_graph.add_node("viewer", 600, 100)
    data_graph.connect(value.id, switch_data.id, "output", "input1")
    data_graph.connect(switch_data.id, ramp.id)
    data_graph.connect(ramp.id, data_viewer.id)
    data_problems = data_graph.validate()
    assert len(data_problems) == 1
    assert "input2" in data_problems[0]
    assert switch_data.title in data_problems[0] or switch_data.id in data_problems[0]

    for runner in (evaluate, evaluate_all):
        with pytest.raises(EvaluationError) as caught:
            runner(data_graph, source)
        diagnostic = caught.value.diagnostic
        assert diagnostic.kind == "missing_input"
        assert diagnostic.severity == "error"
        assert diagnostic.fatal is False
        assert diagnostic.node_id == switch_data.id
        assert "input2" in diagnostic.message

    isolated = GraphEvaluator(data_graph, source, isolate=True)
    scalar = isolated.output(switch_data.id, "output")
    assert scalar is not None and scalar.type is SocketType.SCALAR
    assert scalar.array.shape == (3, 4) and scalar.array.dtype == np.float32
    assert np.array_equal(scalar.array, np.zeros((3, 4), dtype=np.float32))
    assert isolated.failed_nodes == {switch_data.id}
    assert len(isolated.diagnostics) == 1
    isolated_diagnostic = isolated.diagnostics[0]
    assert isolated_diagnostic.kind == "missing_input"
    assert isolated_diagnostic.severity == "error" and isolated_diagnostic.fatal is False
    assert isolated_diagnostic.node_id == switch_data.id and "input2" in isolated_diagnostic.message

    data_result = evaluate_job(data_graph, source)
    assert data_result.completed is True and data_result.cancelled is False
    assert len(data_result.diagnostics) == 1
    data_diagnostic = data_result.diagnostics[0]
    assert data_diagnostic.kind == "missing_input"
    assert data_diagnostic.severity == "error" and data_diagnostic.fatal is False
    assert data_diagnostic.node_id == switch_data.id and "input2" in data_diagnostic.message
    assert data_result.failed_nodes == frozenset({switch_data.id})
    data_image = data_result.images[data_viewer.id]
    expected_ramp_zero = np.zeros((3, 4, 4), dtype=np.float32)
    expected_ramp_zero[..., 3] = 1.0
    assert data_image.shape == (3, 4, 4) and data_image.dtype == np.float32
    assert np.array_equal(data_image, expected_ramp_zero)          # ramp(0), not ramp(0.75)


def test_switch_out_of_range_index_clamps_and_matches_selected_input():
    source = solid((0.1, 0.1, 0.1, 1.0), size=(2, 3))
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    switch = graph.add_node("switch", 300, 0, {"index": 1})
    viewer = graph.add_node("viewer", 500, 0)
    colours = ("#ff0000", "#00ff00", "#0000ff", "#ffffff")
    expected = (
        solid((1.0, 0.0, 0.0, 1.0), size=(2, 3)),
        solid((0.0, 1.0, 0.0, 1.0), size=(2, 3)),
        solid((0.0, 0.0, 1.0, 1.0), size=(2, 3)),
        solid((1.0, 1.0, 1.0, 1.0), size=(2, 3)),
    )
    for index, colour in enumerate(colours, 1):
        node = graph.add_node("color", 100, 80 * index, {"color": colour})
        graph.connect(node.id, switch.id, "output", f"input{index}")
    graph.connect(switch.id, viewer.id)
    for requested, selected in ((0, 0), (-1, 0), (5, 3), (99, 3), (2, 1), (4, 3)):
        graph.set_param(switch.id, "index", requested)
        assert switch.params["index"] == min(4, max(1, requested))
        assert required_inputs("switch", {"index": requested}) == (f"input{selected + 1}",)
        image = evaluate(graph, source)
        assert image.shape == (2, 3, 4) and image.dtype == np.float32
        assert np.allclose(image, expected[selected], atol=1e-6, rtol=0)

    data_graph = CompositorGraph()
    data_graph.add_node("input", 0, 0)
    switch_data = data_graph.add_node("switch_data", 200, 100, {"index": 1})
    ramp = data_graph.add_node("color_ramp", 400, 100)
    data_viewer = data_graph.add_node("viewer", 600, 100)
    values = (0.25, 0.5, 0.75, 1.0)
    for index, value in enumerate(values, 1):
        node = data_graph.add_node("value", 100, 60 * index, {"value": value})
        data_graph.connect(node.id, switch_data.id, "output", f"input{index}")
    data_graph.connect(switch_data.id, ramp.id)
    data_graph.connect(ramp.id, data_viewer.id)
    for requested, selected in ((0, 0), (-1, 0), (5, 3), (99, 3), (2, 1), (4, 3)):
        data_graph.set_param(switch_data.id, "index", requested)
        assert switch_data.params["index"] == min(4, max(1, requested))
        assert required_inputs("switch_data", {"index": requested}) == (f"input{selected + 1}",)
        image = evaluate(data_graph, source)
        assert image.shape == (2, 3, 4) and image.dtype == np.float32
        assert np.allclose(image, solid((values[selected],) * 3 + (1.0,), size=(2, 3)),
                           atol=1e-6, rtol=0)


def test_switch_cache_key_includes_selected_index_and_branch(monkeypatch):
    graph = CompositorGraph()
    input_node = graph.add_node("input", 0, 0)
    branch1 = graph.add_node("exposure", 120, 0, {"gain": 2.0})
    branch2 = graph.add_node("invert", 120, 160)
    switch = graph.add_node("switch", 260, 0, {"index": 1})
    viewer = graph.add_node("viewer", 400, 0)
    graph.connect(input_node.id, branch1.id)
    graph.connect(branch1.id, switch.id, "output", "input1")
    graph.connect(input_node.id, branch2.id)
    graph.connect(branch2.id, switch.id, "output", "input2")
    graph.connect(switch.id, viewer.id)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(3, 4))
    token = "switch-cache"
    cache = NodeCache(8 * 1024 * 1024)
    calls, _without_counting = _processor_counter(monkeypatch)

    first = evaluate_job(graph, source, cache=cache, source_token=token)
    assert Counter(calls)["exposure"] == 1 and Counter(calls)["invert"] == 0
    assert Counter(calls)["switch"] == 1
    assert np.allclose(first.images[viewer.id], solid((0.4, 0.4, 0.4, 1.0), size=(3, 4)),
                       atol=1e-6, rtol=0)

    assert graph.set_param(switch.id, "index", 2)
    second = evaluate_job(graph, source, cache=cache, source_token=token)
    assert Counter(calls)["exposure"] == 1                # branch1 stays cached (no recompute)
    assert Counter(calls)["invert"] == 1 and Counter(calls)["switch"] == 2
    assert np.allclose(second.images[viewer.id], solid((0.8, 0.8, 0.8, 1.0), size=(3, 4)),
                       atol=1e-6, rtol=0)

    assert graph.set_param(switch.id, "index", 1)
    third = evaluate_job(graph, source, cache=cache, source_token=token)
    assert Counter(calls)["exposure"] == 1 and Counter(calls)["invert"] == 1
    assert Counter(calls)["switch"] == 2                  # branch1 + switch reused from cache
    assert np.allclose(third.images[viewer.id], first.images[viewer.id], atol=1e-6, rtol=0)
    assert cache.stats().bytes <= cache.stats().limit_bytes

    fingerprint1 = fingerprint_node(
        GraphNode(switch.id, "switch", params={"index": 1}), {"input1": "branch1", "input2": "branch2"},
        source_token=token, source_shape=(3, 4), frame=0, domain=(3, 4))
    fingerprint2 = fingerprint_node(
        GraphNode(switch.id, "switch", params={"index": 2}), {"input1": "branch1", "input2": "branch2"},
        source_token=token, source_shape=(3, 4), frame=0, domain=(3, 4))
    assert fingerprint1 != fingerprint2


def test_switch_data_lazy_validation_and_missing_default(monkeypatch):
    real = evaluate_module.process_node
    calls: list[str] = []
    forbidden: set[str] = {"time"}

    def guarded(kind, inputs, params, context):
        calls.append(kind)
        if kind in forbidden:
            raise AssertionError(f"unselected scalar branch processor {kind!r} was evaluated")
        return real(kind, inputs, params, context)

    monkeypatch.setattr(evaluate_module, "process_node", guarded)
    source = solid((0.2, 0.2, 0.2, 1.0), size=(2, 3))
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    branch_a = graph.add_node("time", 0, 80, {"frame": 0})
    branch_b = graph.add_node("value", 0, 180, {"value": 0.75})
    switch = graph.add_node("switch_data", 200, 120, {"index": 2})
    ramp = graph.add_node("color_ramp", 380, 120)
    viewer = graph.add_node("viewer", 540, 120)
    graph.connect(branch_a.id, switch.id, "output", "input1")
    graph.connect(branch_b.id, switch.id, "output", "input2")
    graph.connect(switch.id, ramp.id)
    graph.connect(ramp.id, viewer.id)

    image = evaluate(graph, source)
    assert "time" not in calls
    assert Counter(calls) == Counter({"value": 1, "switch_data": 1, "color_ramp": 1})
    assert np.allclose(image, solid((0.75, 0.75, 0.75, 1.0), size=(2, 3)), atol=1e-6, rtol=0)

    calls.clear()
    job = evaluate_job(graph, source)
    assert job.diagnostics == [] and job.completed is True
    assert "time" not in calls
    assert Counter(calls) == Counter({"value": 1, "switch_data": 1, "color_ramp": 1})
    assert np.array_equal(job.images[viewer.id], image)

    assert graph.set_param(switch.id, "index", 1)
    forbidden.clear()
    forbidden.add("value")
    calls.clear()
    image1 = evaluate(graph, source)
    assert "value" not in calls
    assert Counter(calls) == Counter({"time": 1, "switch_data": 1, "color_ramp": 1})
    assert np.allclose(image1, solid((0.0, 0.0, 0.0, 1.0), size=(2, 3)), atol=1e-6, rtol=0)

    validation_graph = CompositorGraph()
    validation_graph.add_node("input", 0, 0)
    value = validation_graph.add_node("value", 0, 100, {"value": 0.5})
    validation_switch = validation_graph.add_node("switch_data", 200, 100, {"index": 2})
    validation_ramp = validation_graph.add_node("color_ramp", 400, 100)
    validation_viewer = validation_graph.add_node("viewer", 600, 100)
    validation_graph.connect(value.id, validation_switch.id, "output", "input2")
    validation_graph.connect(validation_switch.id, validation_ramp.id)
    validation_graph.connect(validation_ramp.id, validation_viewer.id)
    assert validation_graph.validate() == []
    validation_graph.set_param(validation_switch.id, "index", 1)
    problems = validation_graph.validate()
    assert len(problems) == 1 and "input1" in problems[0]
    validation_graph.set_param(validation_switch.id, "index", 2)
    assert validation_graph.validate() == []

    missing_graph = CompositorGraph()
    missing_graph.add_node("input", 0, 0)
    missing_value = missing_graph.add_node("value", 0, 100, {"value": 0.75})
    missing_switch = missing_graph.add_node("switch_data", 200, 100, {"index": 2})
    missing_ramp = missing_graph.add_node("color_ramp", 400, 100)
    missing_viewer = missing_graph.add_node("viewer", 600, 100)
    missing_graph.connect(missing_value.id, missing_switch.id, "output", "input1")
    missing_graph.connect(missing_switch.id, missing_ramp.id)
    missing_graph.connect(missing_ramp.id, missing_viewer.id)
    assert len(missing_graph.validate()) == 1 and "input2" in missing_graph.validate()[0]
    for runner in (evaluate, evaluate_all):
        with pytest.raises(EvaluationError) as caught:
            runner(missing_graph, source)
        diagnostic = caught.value.diagnostic
        assert diagnostic.kind == "missing_input" and diagnostic.severity == "error"
        assert diagnostic.fatal is False and diagnostic.node_id == missing_switch.id
        assert "input2" in diagnostic.message
    isolated = GraphEvaluator(missing_graph, source, isolate=True)
    scalar = isolated.output(missing_switch.id, "output")
    assert scalar is not None and scalar.type is SocketType.SCALAR
    assert scalar.array.shape == (2, 3) and scalar.array.dtype == np.float32
    assert np.array_equal(scalar.array, np.zeros((2, 3), dtype=np.float32))
    assert isolated.failed_nodes == {missing_switch.id}
    assert len(isolated.diagnostics) == 1
    missing_job = evaluate_job(missing_graph, source)
    assert missing_job.failed_nodes == frozenset({missing_switch.id})
    assert len(missing_job.diagnostics) == 1
    missing_diagnostic = missing_job.diagnostics[0]
    assert missing_diagnostic.kind == "missing_input" and missing_diagnostic.fatal is False
    assert missing_diagnostic.node_id == missing_switch.id and "input2" in missing_diagnostic.message
    expected_ramp_zero = np.zeros((2, 3, 4), dtype=np.float32)
    expected_ramp_zero[..., 3] = 1.0
    assert np.array_equal(missing_job.images[missing_viewer.id], expected_ramp_zero)

    clamp_graph = CompositorGraph()
    clamp_graph.add_node("input", 0, 0)
    clamp_switch = clamp_graph.add_node("switch_data", 200, 100, {"index": 1})
    clamp_ramp = clamp_graph.add_node("color_ramp", 400, 100)
    clamp_viewer = clamp_graph.add_node("viewer", 600, 100)
    values = (0.25, 0.5, 0.75, 1.0)
    for index, value in enumerate(values, 1):
        node = clamp_graph.add_node("value", 100, 60 * index, {"value": value})
        clamp_graph.connect(node.id, clamp_switch.id, "output", f"input{index}")
    clamp_graph.connect(clamp_switch.id, clamp_ramp.id)
    clamp_graph.connect(clamp_ramp.id, clamp_viewer.id)
    for requested, selected in ((0, 0), (-1, 0), (5, 3), (99, 3)):
        clamp_graph.set_param(clamp_switch.id, "index", requested)
        assert required_inputs("switch_data", {"index": requested}) == (f"input{selected + 1}",)
        forbidden.clear()
        calls.clear()
        image = evaluate(clamp_graph, source)
        assert np.allclose(image, solid((values[selected],) * 3 + (1.0,), size=(2, 3)),
                           atol=1e-6, rtol=0)

    for kind in ("switch", "switch_data"):
        spec = NODE_KINDS[kind]
        assert tuple(socket.key for socket in spec.inputs) == ("input1", "input2", "input3", "input4")
        assert all(socket.required for socket in spec.inputs)
        assert default_params(kind) == {"index": 1}
        index_spec = spec.param("index")
        assert (index_spec.kind, index_spec.minimum, index_spec.maximum, index_spec.default) == (
            "int", 1, 4, 1)
    assert NODE_KINDS["switch"].inputs[0].type is SocketType.IMAGE
    assert NODE_KINDS["switch_data"].inputs[0].type is SocketType.SCALAR
