"""Window-owned evaluation job plumbing: a `QRunnable` job and its signal bridge.

This module must stay free of widgets and GUI-thread state.  The job receives plain graph / array /
cache / cancel / token arguments, calls the injected runner off the GUI thread, and reports the
`EvaluationResult` (or an error-wrapped result) through a `QObject` signal so the window can apply it
on the GUI thread.  The window owns the single-thread `QThreadPool` that runs the job.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Signal

from ...compositor.diagnostics import EvaluationDiagnostic
from ...compositor.evaluate import EvaluationResult
from ...compositor.graph import CompositorGraph


class EvaluationSignals(QObject):
    """Signal bridge between a worker thread and the owning window.

    Attributes:
        finished: Emitted as `(result, generation)` after the runner returns or fails.
    """

    finished = Signal(object, int)


class EvaluationJob(QRunnable):
    """One compositor evaluation job, run by the window-owned thread pool.

    Args:
        runner: Callable matching `evaluate_job`'s signature; invoked off the GUI thread.
        graph: The graph snapshot to evaluate.
        image: The source image array snapshot.
        source_path: Directory used to resolve relative Read Image parameters.
        frame: Evaluation frame number.
        cache: Optional session cache passed through to the runner.
        source_token: Source identity token passed through to the runner.
        generation: The window's evaluation generation token echoed back for stale-result checks.
        signals: The window's signal bridge.
        cancel: Optional zero-argument callable polled by the runner.
    """

    def __init__(self, runner: Callable[..., EvaluationResult], graph: CompositorGraph, image: Any, *,
                 source_path: str = "", frame: int = 0, cache=None, source_token=None, generation: int,
                 signals: EvaluationSignals, cancel=None):
        super().__init__()
        self._runner = runner
        self._graph = graph
        self._image = image
        self._source_path = source_path
        self._frame = int(frame)
        self._cache = cache
        self._source_token = source_token
        self._generation = int(generation)
        self._signals = signals
        self._cancel = cancel

    def run(self) -> None:  # noqa: D102 - QRunnable entry point
        """Call the runner and emit its result; wrap any exception as an error diagnostic."""
        try:
            result = self._runner(
                self._graph,
                self._image,
                source_path=self._source_path,
                frame=self._frame,
                cache=self._cache,
                cancel=self._cancel,
                source_token=self._source_token,
            )
        except Exception as exc:  # noqa: BLE001 - a broken job must surface, not crash the pool
            diagnostic = EvaluationDiagnostic(
                severity="error",
                node_id="",
                kind="evaluation",
                title="Evaluation failed",
                message=str(exc),
                detail=f"{type(exc).__name__}: {exc}",
                fatal=True,
            )
            result = EvaluationResult(
                images={},
                diagnostics=[diagnostic],
                failed_nodes=frozenset(),
                graph=self._graph,
                source_token=self._source_token,
                frame=self._frame,
                completed=False,
                cancelled=False,
            )
        self._signals.finished.emit(result, self._generation)


__all__ = ["EvaluationJob", "EvaluationSignals"]
