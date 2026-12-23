"""Saving and loading compositor graphs in QSettings, one per source path, plus named presets.

The per-source store is a single JSON object under `compositor/graphs`:

    {"<source path>": {…graph…}, "": {…the toolbar's default graph…}}

Opening an image restores its graph; an unseen path gets a fresh one.  Named node setups ("presets")
live separately under `compositor/presets` as `{"<name>": {…graph…}}`.  Undo history is not stored.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from .colour import DEFAULT_DISPLAY_TRANSFORM_ID, display_transform_ids
from .graph import CompositorGraph

if TYPE_CHECKING:                                    # the core stays importable without Qt; persistence needs it
    from PySide6.QtCore import QSettings

GRAPHS_KEY = "compositor/graphs"
PRESETS_KEY = "compositor/presets"
DISPLAY_TRANSFORM_KEY = "compositor/display_transform"


def graph_key(source_path: str | Path | None) -> str:
    """The key a source path's graph is stored under (the empty key for the default graph)."""
    return str(source_path) if source_path else ""


def _read_store(settings: QSettings, key: str) -> dict:
    """A JSON object under `key`; malformed / missing data reads as empty."""
    raw = settings.value(key, "")
    if isinstance(raw, dict):
        return dict(raw)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_store(settings: QSettings, key: str, store: dict) -> None:
    settings.setValue(key, json.dumps(store))


def load_display_transform(settings: QSettings) -> str:
    """The saved display transform id; missing, malformed or unknown values fall back to sRGB."""
    raw = settings.value(DISPLAY_TRANSFORM_KEY, "")
    if isinstance(raw, str) and raw in display_transform_ids():
        return raw
    return DEFAULT_DISPLAY_TRANSFORM_ID


def save_display_transform(settings: QSettings, transform_id: str) -> None:
    """Save the selected display transform id (the caller resolves unknown ids to the default first)."""
    settings.setValue(DISPLAY_TRANSFORM_KEY, str(transform_id))


def load_graph(settings: QSettings, source_path: str | Path | None) -> CompositorGraph:
    """The stored graph for a source path, or a fresh default graph."""
    data = _read_store(settings, GRAPHS_KEY).get(graph_key(source_path))
    if isinstance(data, dict):
        try:
            return CompositorGraph.from_dict(data)
        except (TypeError, ValueError, KeyError):
            pass
    return CompositorGraph.default()


def save_graph(settings: QSettings, source_path: str | Path | None, graph: CompositorGraph) -> None:
    """Store `graph` under the source path's key (the rest of the store is kept)."""
    store = _read_store(settings, GRAPHS_KEY)
    store[graph_key(source_path)] = graph.to_dict()
    _write_store(settings, GRAPHS_KEY, store)


def forget_graph(settings: QSettings, source_path: str | Path | None) -> None:
    """Remove a source path's stored graph, if any."""
    store = _read_store(settings, GRAPHS_KEY)
    if store.pop(graph_key(source_path), None) is not None:
        _write_store(settings, GRAPHS_KEY, store)


# --- named node setups (presets) ---------------------------------------------------------------------------------
def load_presets(settings: QSettings) -> dict[str, CompositorGraph]:
    """Every saved node setup, by name (malformed entries are skipped)."""
    presets: dict[str, CompositorGraph] = {}
    for name, data in _read_store(settings, PRESETS_KEY).items():
        if not isinstance(name, str) or not isinstance(data, dict):
            continue
        try:
            presets[name] = CompositorGraph.from_dict(data)
        except (TypeError, ValueError, KeyError):
            continue
    return presets


def save_preset(settings: QSettings, name: str, graph: CompositorGraph) -> None:
    """Store `graph` as the named preset, replacing a previous one with that name."""
    name = name.strip()
    if not name:
        raise ValueError("a preset needs a name")
    store = _read_store(settings, PRESETS_KEY)
    store[name] = graph.to_dict()
    _write_store(settings, PRESETS_KEY, store)


def delete_preset(settings: QSettings, name: str) -> bool:
    """Remove the named preset; returns whether it existed."""
    store = _read_store(settings, PRESETS_KEY)
    if store.pop(name, None) is None:
        return False
    _write_store(settings, PRESETS_KEY, store)
    return True


__all__ = ["GRAPHS_KEY", "PRESETS_KEY", "DISPLAY_TRANSFORM_KEY", "graph_key", "load_display_transform",
           "save_display_transform", "load_graph", "save_graph", "forget_graph", "load_presets", "save_preset",
           "delete_preset"]
