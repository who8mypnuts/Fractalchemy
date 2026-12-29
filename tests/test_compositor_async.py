"""The compositor's Qt-free asynchronous evaluation job: snapshots, cancellation, isolation and cache.

WP5-1 pins the job/result model used by the window worker (WP5-5) and the session cache (WP5-2):
`evaluate_job` snapshots its graph and input, evaluates every reachable node at most once in
topological order with deterministic cancellation checkpoints, isolates per-node failures into the
single shared diagnostic model, and returns fresh result image copies.  Legacy `evaluate` /
`evaluate_all` remain strict.
"""

from __future__ import annotations

import inspect
from collections import Counter
from importlib import import_module

import numpy as np
import pytest

from fractalchemy.compositor import (EVALUATION_VERSION, CompositorGraph, EvaluationCancelled,
                                     EvaluationDiagnostic, EvaluationError, EvaluationResult, NodeCache,
                                     evaluate, evaluate_all, evaluate_job, fingerprint_node)
from fractalchemy.compositor import diagnostics as diagnostics_module

evaluate_module = import_module("fractalchemy.compositor.evaluate")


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
