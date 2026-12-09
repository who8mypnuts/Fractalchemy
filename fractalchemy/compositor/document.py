"""The compositor document: the graph plus its source path, edit operations and gesture-level undo.

A small, Qt-free document (the window subscribes with `add_listener`).  Every mutating operation
records the state **before** the edit and announces the change; an operation that changes nothing
records and announces nothing.  Undo is gesture-level: the window calls `begin_gesture()` on a
slider press or a node drag and `end_gesture()` on release, so the whole sweep is one step.  The
undo history is never persisted.
"""

from __future__ import annotations

from typing import Callable

from .graph import CompositorGraph, GraphNode
from .nodes import NODE_KINDS

UNDO_LIMIT = 200


class CompositorDocument:
    """The graph being edited and its undo history (see the module docstring)."""

    def __init__(self, graph: CompositorGraph | None = None, source_path: str = ""):
        self.graph = graph if graph is not None else CompositorGraph.default()
        self.source_path = source_path
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._listeners: list[Callable[[], None]] = []
        self._gesture = False
        self._gesture_recorded = False

    # --- listeners ------------------------------------------------------------------------------------------
    def add_listener(self, callback: Callable[[], None]) -> None:
        """Call `callback()` after every change (undo / redo included)."""
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        """Stop calling `callback`."""
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify(self) -> None:
        for callback in list(self._listeners):
            callback()

    # --- undo -----------------------------------------------------------------------------------------------
    @property
    def can_undo(self) -> bool:
        """Whether there is a step to undo."""
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        """Whether there is a step to redo."""
        return bool(self._redo)

    def begin_gesture(self) -> None:
        """Start a merge window: every edit until `end_gesture` is one undo step."""
        self._gesture = True
        self._gesture_recorded = False

    def end_gesture(self) -> None:
        """Close the merge window opened by `begin_gesture`."""
        self._gesture = False
        self._gesture_recorded = False

    def _record(self, before: dict) -> None:
        if self._gesture and self._gesture_recorded:
            return
        self._undo.append(before)
        if len(self._undo) > UNDO_LIMIT:
            del self._undo[0]
        self._redo.clear()
        if self._gesture:
            self._gesture_recorded = True

    def undo(self) -> bool:
        """Undo the last gesture; returns whether anything was undone."""
        if not self._undo:
            return False
        self._redo.append(self.graph.to_dict())
        self.graph = CompositorGraph.from_dict(self._undo.pop())
        self._gesture_recorded = False
        self._notify()
        return True

    def redo(self) -> bool:
        """Redo the last undone gesture; returns whether anything was redone."""
        if not self._redo:
            return False
        self._undo.append(self.graph.to_dict())
        self.graph = CompositorGraph.from_dict(self._redo.pop())
        self._gesture_recorded = False
        self._notify()
        return True

    # --- edits ----------------------------------------------------------------------------------------------
    def _apply(self, action: Callable[[], object]):
        """Run `action`; record and announce it only when it changed the graph."""
        before = self.graph.to_dict()
        result = action()
        if self.graph.to_dict() == before:
            return result, False
        self._record(before)
        self._notify()
        return result, True

    def set_graph(self, graph: CompositorGraph, source_path: str | None = None) -> None:
        """Replace the graph (loading a saved one / another source): history is reset, listeners fire."""
        self.graph = graph
        if source_path is not None:
            self.source_path = source_path
        self._undo.clear()
        self._redo.clear()
        self._gesture = False
        self._gesture_recorded = False
        self._notify()

    def add_node(self, kind: str, x: float, y: float, params: dict[str, float] | None = None) -> GraphNode | None:
        """Add a grading node; returns it (or None for an unknown kind)."""
        if kind not in NODE_KINDS:
            return None
        node, _changed = self._apply(lambda: self.graph.add_node(kind, x, y, params))
        return node

    def remove_node(self, node_id: str) -> bool:
        """Remove a node and its links (the input and viewer refuse)."""
        try:
            _result, changed = self._apply(lambda: self.graph.remove_node(node_id))
        except ValueError:
            return False
        return changed

    def move_node(self, node_id: str, x: float, y: float) -> bool:
        """Move a node."""
        return self._apply(lambda: self.graph.move_node(node_id, x, y))[1]

    def set_param(self, node_id: str, name: str, value: float) -> bool:
        """Set a parameter."""
        return self._apply(lambda: self.graph.set_param(node_id, name, value))[1]

    def connect(self, source: str, target: str) -> bool:
        """Wire two nodes (cycles raise `ValueError` from the graph)."""
        return self._apply(lambda: self.graph.connect(source, target))[1]

    def disconnect(self, target: str) -> bool:
        """Remove the input of `target`."""
        return self._apply(lambda: self.graph.disconnect(target))[1]

    def remove_link(self, link) -> bool:
        """Remove exactly one link."""
        return self._apply(lambda: self.graph.remove_link(link))[1]

    def duplicate_node(self, node_id: str) -> GraphNode | None:
        """Copy a grading node (same parameters, offset 32 px, no links)."""
        node = self.graph.nodes.get(node_id)
        if node is None or not node.removable:
            return None
        return self.add_node(node.kind, node.x + 32.0, node.y + 32.0, dict(node.params))


__all__ = ["CompositorDocument", "UNDO_LIMIT"]
