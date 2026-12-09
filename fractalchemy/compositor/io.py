"""Saving and loading compositor graphs in QSettings, one per source path.

The store is a single JSON object under `compositor/graphs`:

    {"<source path>": {…graph…}, "": {…the toolbar's default graph…}}

Opening an image restores its graph; an unseen path gets a fresh one.  Undo history is not stored.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from .graph import CompositorGraph

if TYPE_CHECKING:                                    # the core stays importable without Qt; persistence needs it
    from PySide6.QtCore import QSettings

GRAPHS_KEY = "compositor/graphs"


def graph_key(source_path: str | Path | None) -> str:
    """The key a source path's graph is stored under (the empty key for the default graph)."""
    return str(source_path) if source_path else ""


def _read_all(settings: QSettings) -> dict:
    raw = settings.value(GRAPHS_KEY, "")
    if isinstance(raw, dict):
        return dict(raw)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_graph(settings: QSettings, source_path: str | Path | None) -> CompositorGraph:
    """The stored graph for a source path, or a fresh default graph."""
    data = _read_all(settings).get(graph_key(source_path))
    if isinstance(data, dict):
        try:
            return CompositorGraph.from_dict(data)
        except (TypeError, ValueError, KeyError):
            pass
    return CompositorGraph.default()


def save_graph(settings: QSettings, source_path: str | Path | None, graph: CompositorGraph) -> None:
    """Store `graph` under the source path's key (the rest of the store is kept)."""
    store = _read_all(settings)
    store[graph_key(source_path)] = graph.to_dict()
    settings.setValue(GRAPHS_KEY, json.dumps(store))


def forget_graph(settings: QSettings, source_path: str | Path | None) -> None:
    """Remove a source path's stored graph, if any."""
    store = _read_all(settings)
    if store.pop(graph_key(source_path), None) is not None:
        settings.setValue(GRAPHS_KEY, json.dumps(store))


__all__ = ["GRAPHS_KEY", "graph_key", "load_graph", "save_graph", "forget_graph"]
