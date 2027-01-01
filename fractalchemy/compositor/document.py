"""The compositor document: the graph plus its source path, edit operations and gesture-level undo.

A small, Qt-free document (the window subscribes with `add_listener`).  Every mutating operation
records the state **before** the edit and announces the change; an operation that changes nothing
records and announces nothing.  Undo is gesture-level: the window calls `begin_gesture()` on a
slider press or a node drag and `end_gesture()` on release, so the whole sweep is one step.  The
undo history is never persisted.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from typing import Callable, Iterable

from .clipboard import validate_payload
from .effects import EffectFragment, apply_effect_to_graph
from .graph import CompositorGraph, GraphNode, Link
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
        self.graph_replace_count = 0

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
        """Replace the graph (loading a saved one): history is reset, listeners fire."""
        self.graph = graph
        if source_path is not None:
            self.source_path = source_path
        self._undo.clear()
        self._redo.clear()
        self._gesture = False
        self._gesture_recorded = False
        self._notify()

    def set_source_path(self, source_path: str) -> None:
        """Point the same graph at another source: the graph stays, the undo history is cleared.

        Switching source images starts a fresh edit session on the new path — the node setup is kept
        (and re-persisted under the new path by the caller) but the `_undo` / `_redo` stacks and any
        pending gesture state are dropped, so edits made on the old source can never be restored here.
        Switching to the same path is an early-return no-op that keeps the history (exact string
        comparison).  Listeners fire once so undo/redo actions refresh.
        """
        if source_path == self.source_path:
            return
        self.source_path = source_path
        self._undo.clear()
        self._redo.clear()
        self._gesture = False
        self._gesture_recorded = False
        self._notify()

    def apply_effect(self, link: Link, fragment: EffectFragment) -> list[str]:
        """Splice an effect in place of `link` as one undo step; returns the fresh node ids.

        Raises:
            ValueError: For an invalid fragment or link; nothing is recorded or announced.
        """
        return self._apply(lambda: apply_effect_to_graph(self.graph, fragment, link))[0]

    def replace_graph(self, graph: CompositorGraph) -> bool:
        """Replace the whole graph as one undo step (loading a preset); returns whether it changed."""
        before = self.graph.to_dict()
        self.graph = graph
        if self.graph.to_dict() == before:
            return False
        self.graph_replace_count += 1
        self._record(before)
        self._notify()
        return True

    def add_node(self, kind: str, x: float, y: float, params: dict | None = None) -> GraphNode | None:
        """Add a node; returns it (or None for an unknown kind)."""
        if kind not in NODE_KINDS:
            return None
        node, _changed = self._apply(lambda: self.graph.add_node(kind, x, y, params))
        return node

    def add_viewer(self, x: float, y: float) -> GraphNode:
        """Add another Output (viewer) node as one undo step."""
        node, _changed = self._apply(lambda: self.graph.add_node("viewer", x, y))
        return node

    def remove_node(self, node_id: str) -> bool:
        """Remove a node and its links (the input and viewer refuse)."""
        try:
            _result, changed = self._apply(lambda: self.graph.remove_node(node_id))
        except ValueError:
            return False
        return changed

    def can_remove(self, node_id: str) -> bool:
        """Whether `node_id` may be deleted (the Input node and the last Output node may not)."""
        node = self.graph.nodes.get(node_id)
        if node is None:
            return False
        if node.kind == "viewer":
            return len(self.graph.viewer_nodes()) > 1
        return node.removable

    def remove_nodes(self, ids: Iterable[str]) -> list[str]:
        """Remove several nodes and their links as one undo step; returns the removed ids in input order.

        Unique existing ids are processed in input order; unknown ids are skipped.  The Input node is
        never removed, and among several selected Output nodes at most `viewer_count - 1` are removed
        (in input order), so at least one Output always remains.  When nothing can be removed the
        graph is unchanged and nothing is recorded or announced.
        """
        ordered = [node_id for node_id in dict.fromkeys(ids) if node_id in self.graph.nodes]
        budget = len(self.graph.viewer_nodes()) - 1
        scheduled: list[str] = []
        for node_id in ordered:
            node = self.graph.nodes[node_id]
            if node.kind == "viewer":
                if budget <= 0:
                    continue
                budget -= 1
            elif not node.removable:
                continue
            scheduled.append(node_id)

        def remove() -> list[str]:
            removed = []
            for node_id in scheduled:
                if self.graph.remove_node(node_id):
                    removed.append(node_id)
            return removed

        return self._apply(remove)[0]

    def move_node(self, node_id: str, x: float, y: float) -> bool:
        """Move a node."""
        return self._apply(lambda: self.graph.move_node(node_id, x, y))[1]

    def move_nodes(self, mapping: Mapping[str, tuple[float, float]]) -> bool:
        """Move several nodes to absolute positions as one undo step; returns whether any moved.

        Unknown ids are skipped.  Non-finite coordinates raise `ValueError` without mutating the
        graph, and a mapping in which nothing differs records and announces nothing.
        """
        entries: list[tuple[str, float, float]] = []
        for node_id, (x, y) in mapping.items():
            fx, fy = float(x), float(y)
            if not (math.isfinite(fx) and math.isfinite(fy)):
                raise ValueError("node positions must be finite")
            if node_id in self.graph.nodes:
                entries.append((node_id, fx, fy))

        def move() -> bool:
            changed = False
            for node_id, x, y in entries:
                changed |= self.graph.move_node(node_id, x, y)
            return changed

        return self._apply(move)[1]

    def set_param(self, node_id: str, name: str, value) -> bool:
        """Set a parameter."""
        return self._apply(lambda: self.graph.set_param(node_id, name, value))[1]

    def set_muted(self, node_id: str, muted: bool) -> bool:
        """Set a mutable node's muted state; records one undo step only when it changes."""
        node = self.graph.nodes.get(node_id)
        if node is None or node.kind in ("input", "viewer"):
            return False
        target = bool(muted)
        if bool(node.muted) == target:
            return False

        def apply() -> bool:
            """Flip the node's muted flag in place."""
            self.graph.nodes[node_id].muted = target
            return target

        _result, changed = self._apply(apply)
        return changed

    def toggle_muted(self, node_id: str) -> bool:
        """Flip a mutable node's muted state; return the new state (false for unknown/protected)."""
        node = self.graph.nodes.get(node_id)
        if node is None or node.kind in ("input", "viewer"):
            return False
        target = not bool(node.muted)
        self.set_muted(node_id, target)
        return target

    def set_muted_many(self, ids: Iterable[str], muted: bool) -> list[str]:
        """Set several nodes' muted state as one undo step; returns the changed ids in unique input order.

        Eligible nodes are the existing ones whose kind is neither `input` nor `viewer`; a node whose
        state already equals `muted` is left alone.  When nothing changes the graph is untouched and
        nothing is recorded or announced.
        """
        target = bool(muted)
        changed: list[str] = []

        def apply() -> bool:
            any_changed = False
            for node_id in dict.fromkeys(ids):
                node = self.graph.nodes.get(node_id)
                if node is None or node.kind in ("input", "viewer"):
                    continue
                if bool(node.muted) != target:
                    node.muted = target
                    changed.append(node_id)
                    any_changed = True
            return any_changed

        self._apply(apply)
        return changed

    def connect(self, source: str, target: str, source_socket: str | None = None,
                target_socket: str | None = None) -> bool:
        """Wire two sockets (cycles raise `ValueError` from the graph)."""
        return self._apply(lambda: self.graph.connect(source, target, source_socket, target_socket))[1]

    def disconnect(self, target: str, socket: str | None = None) -> bool:
        """Remove the input (or one input socket) of `target`."""
        return self._apply(lambda: self.graph.disconnect(target, socket))[1]

    def remove_link(self, link) -> bool:
        """Remove exactly one link."""
        return self._apply(lambda: self.graph.remove_link(link))[1]

    def remove_links(self, links: Iterable[Link]) -> int:
        """Remove several links as one undo step; returns how many were present."""
        links = list(links)

        def remove() -> int:
            return sum(1 for link in links if self.graph.remove_link(link))

        return self._apply(remove)[0]

    def insert_on_link(self, link: Link, kind: str, x: float, y: float) -> GraphNode | None:
        """Split `link` with a new grading node (one undo step); returns it or None if refused."""
        if kind not in NODE_KINDS:
            return None
        try:
            node, _changed = self._apply(lambda: self.graph.insert_on_link(link, kind, x, y))
        except ValueError:
            return None
        return node

    def splice_on_link(self, link: Link, node_id: str) -> bool:
        """Insert an existing unwired node into `link` (one undo step)."""
        try:
            return self._apply(lambda: self.graph.splice_on_link(link, node_id))[1]
        except ValueError:
            return False

    def duplicate_node(self, node_id: str) -> GraphNode | None:
        """Copy a node (same parameters, offset 32 px, no links)."""
        node = self.graph.nodes.get(node_id)
        if node is None or not node.removable:
            return None
        return self.add_node(node.kind, node.x + 32.0, node.y + 32.0, dict(node.params))

    def paste_nodes(self, payload: Mapping, offset: tuple[float, float] = (32.0, 32.0)) -> list[str]:
        """Paste a validated clipboard payload as one undo step; returns the fresh ids in node order.

        The payload goes through the shared clipboard validator before anything mutates: an invalid
        payload raises `ValueError` with the graph, history and listeners untouched.  Fresh ids come
        from the graph's id generator, positions gain `offset`, parameters / titles / muted flags are
        deep copies, and the internal links are remapped to the fresh ids — nothing links to a
        pre-existing node.  An empty payload pastes nothing and records nothing.
        """
        normalized = validate_payload(payload)
        nodes = normalized["nodes"]
        if not nodes:
            return []
        dx, dy = float(offset[0]), float(offset[1])

        def paste() -> list[str]:
            fresh_ids: list[str] = []
            mapping: dict[str, str] = {}
            for node in nodes:
                created = self.graph.add_node(node["kind"], float(node["x"]) + dx, float(node["y"]) + dy,
                                              copy.deepcopy(node["params"]))
                created.title_override = node["title"]
                created.muted = bool(node["muted"])
                mapping[node["id"]] = created.id
                fresh_ids.append(created.id)
            for link in normalized["links"]:
                self.graph.connect(mapping[link["source"]], mapping[link["target"]],
                                   link["source_socket"], link["target_socket"])
            return fresh_ids

        return self._apply(paste)[0]

    def reset_to_default(self) -> bool:
        """Replace the graph with a fresh Input → Output as one undo step."""
        return self.replace_graph(CompositorGraph.default())


__all__ = ["CompositorDocument", "UNDO_LIMIT"]
