"""The compositor graph: nodes, links, validation and topological order — plain Python, no Qt.

One input, one viewer, any number of grading nodes.  A link carries the single data type (an image)
from one node's output to another node's input; every node except the input has at most one incoming
link (connecting another replaces it), and a cycle is refused at `connect` time, not merely flagged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .nodes import NODE_KINDS, default_params


@dataclass
class GraphNode:
    """One node of the graph.

    Attributes:
        id: Stable identifier within the graph.
        kind: One of `nodes.NODE_KINDS`.
        x: Canvas x of the node's top-left corner (world coordinates).
        y: Canvas y of the node's top-left corner.
        params: Editable parameter values (input / viewer: empty).
    """
    id: str
    kind: str
    x: float = 0.0
    y: float = 0.0
    params: dict[str, float] = field(default_factory=dict)

    @property
    def title(self) -> str:
        """The node kind's display title."""
        return NODE_KINDS.get(self.kind, NODE_KINDS["exposure"]).title

    @property
    def removable(self) -> bool:
        """Whether the user may delete this node."""
        return NODE_KINDS.get(self.kind, NODE_KINDS["exposure"]).removable

    def copy(self) -> "GraphNode":
        """An independent copy (id included)."""
        return GraphNode(self.id, self.kind, self.x, self.y, dict(self.params))


@dataclass(frozen=True)
class Link:
    """A wire: the output of `source` feeds the input of `target`."""
    source: str
    target: str


class CompositorGraph:
    """The node graph (see the module docstring)."""

    def __init__(self, nodes: Iterable[GraphNode] | None = None, links: Iterable[Link] | None = None):
        self.nodes: dict[str, GraphNode] = {}
        for node in nodes or ():
            self.nodes[node.id] = node
        self.links: list[Link] = list(links or ())
        self._counter = 0

    # --- construction --------------------------------------------------------------------------------------
    @classmethod
    def default(cls) -> "CompositorGraph":
        """A fresh graph: the input wired straight to the viewer."""
        graph = cls()
        input_node = graph.add_node("input", 40.0, 140.0)
        viewer = graph.add_node("viewer", 480.0, 100.0)
        graph.connect(input_node.id, viewer.id)
        return graph

    def _new_id(self, kind: str) -> str:
        while True:
            self._counter += 1
            candidate = f"{kind}-{self._counter}"
            if candidate not in self.nodes:
                return candidate

    def add_node(self, kind: str, x: float, y: float, params: dict[str, float] | None = None) -> GraphNode:
        """Add a node of `kind` at (x, y); extra `params` override the defaults."""
        if kind not in NODE_KINDS:
            raise ValueError(f"unknown node kind {kind!r}")
        node = GraphNode(self._new_id(kind), kind, float(x), float(y), default_params(kind))
        if params:
            for spec in NODE_KINDS[kind].params:
                if spec.name in params:
                    node.params[spec.name] = spec.clamp(float(params[spec.name]))
        self.nodes[node.id] = node
        return node

    # --- lookups -------------------------------------------------------------------------------------------
    def input_node(self) -> GraphNode | None:
        """The one input node, if present."""
        return next((node for node in self.nodes.values() if node.kind == "input"), None)

    def viewer_node(self) -> GraphNode | None:
        """The one viewer (Output) node, if present."""
        return next((node for node in self.nodes.values() if node.kind == "viewer"), None)

    def incoming(self, target: str) -> Link | None:
        """The link feeding `target`, if any."""
        return next((link for link in self.links if link.target == target), None)

    def source_of(self, target: str) -> str | None:
        """The id of the node feeding `target`, if any."""
        link = self.incoming(target)
        return link.source if link is not None else None

    # --- editing -------------------------------------------------------------------------------------------
    def set_param(self, node_id: str, name: str, value: float) -> bool:
        """Set one parameter (clamped); returns whether it changed."""
        node = self.nodes.get(node_id)
        if node is None:
            return False
        for spec in NODE_KINDS.get(node.kind, NODE_KINDS["exposure"]).params:
            if spec.name == name:
                v = spec.clamp(value)
                if node.params.get(name) == v:
                    return False
                node.params[name] = v
                return True
        return False

    def move_node(self, node_id: str, x: float, y: float) -> bool:
        """Move a node; returns whether it moved."""
        node = self.nodes.get(node_id)
        if node is None:
            return False
        if node.x == float(x) and node.y == float(y):
            return False
        node.x, node.y = float(x), float(y)
        return True

    def remove_node(self, node_id: str) -> bool:
        """Remove a node and every link touching it (the input and viewer are protected)."""
        node = self.nodes.get(node_id)
        if node is None:
            return False
        if not node.removable:
            raise ValueError(f"the {node.title} node cannot be removed")
        del self.nodes[node_id]
        self.links = [link for link in self.links if link.source != node_id and link.target != node_id]
        return True

    def connect(self, source: str, target: str) -> bool:
        """Wire `source`'s output to `target`'s input, replacing its previous input.

        Raises:
            ValueError: For unknown nodes, a self-link or a link that would create a cycle.
        """
        if source == target:
            raise ValueError("a node cannot feed itself")
        if source not in self.nodes or target not in self.nodes:
            raise ValueError("connecting unknown nodes")
        if self._reaches(target, source):
            raise ValueError("that connection would create a cycle")
        if self.nodes[source].kind == "viewer":
            raise ValueError("the Output node has no output")
        if self.nodes[target].kind == "input":
            raise ValueError("the Input node has no input")
        if any(link.source == source and link.target == target for link in self.links):
            return False
        self.links = [link for link in self.links if link.target != target]
        self.links.append(Link(source, target))
        return True

    def disconnect(self, target: str) -> bool:
        """Remove the link feeding `target`; returns whether there was one."""
        before = len(self.links)
        self.links = [link for link in self.links if link.target != target]
        return len(self.links) != before

    def remove_link(self, link: Link) -> bool:
        """Remove exactly this link, if present."""
        if link not in self.links:
            return False
        self.links.remove(link)
        return True

    def _reaches(self, start: str, goal: str) -> bool:
        """Whether `goal` is reachable from `start` following links downstream."""
        stack = [start]
        seen: set[str] = set()
        while stack:
            node = stack.pop()
            if node == goal:
                return True
            if node in seen:
                continue
            seen.add(node)
            stack.extend(link.target for link in self.links if link.source == node)
        return False

    # --- validation / order --------------------------------------------------------------------------------
    def validate(self) -> list[str]:
        """Structural problems with the graph (an empty list means it can be evaluated)."""
        problems: list[str] = []
        inputs = [n for n in self.nodes.values() if n.kind == "input"]
        viewers = [n for n in self.nodes.values() if n.kind == "viewer"]
        if not inputs:
            problems.append("the graph has no Input node")
        if len(inputs) > 1:
            problems.append("the graph has more than one Input node")
        if not viewers:
            problems.append("the graph has no Output node")
        if len(viewers) > 1:
            problems.append("the graph has more than one Output node")
        for link in self.links:
            if link.source not in self.nodes or link.target not in self.nodes:
                problems.append("a link points at a missing node")
                break
        if self._has_cycle():
            problems.append("the graph contains a cycle")
        for node in self.nodes.values():
            if node.kind in ("input", "viewer"):
                continue
            if self.source_of(node.id) is None:
                problems.append(f"the {node.title} node has no input")
            elif not self._feeds_viewer(node.id):
                problems.append(f"the {node.title} node does not feed the Output node")
        viewers = viewers[:1]
        if viewers and self.source_of(viewers[0].id) is None:
            problems.append("the Output node has no input")
        return problems

    def _has_cycle(self) -> bool:
        return len(self._topological(include_unreachable=True)) != len(self.nodes)

    def topological_order(self) -> list[str]:
        """Node ids from source to sink (only the nodes that can reach the viewer or are inputs)."""
        return self._topological(include_unreachable=False)

    def _topological(self, include_unreachable: bool) -> list[str]:
        indegree = {node_id: 0 for node_id in self.nodes}
        targets: dict[str, list[str]] = {node_id: [] for node_id in self.nodes}
        for link in self.links:
            if link.source in indegree and link.target in indegree:
                indegree[link.target] += 1
                targets[link.source].append(link.target)
        ready = [node_id for node_id, degree in indegree.items() if degree == 0]
        order: list[str] = []
        while ready:
            node_id = ready.pop(0)
            order.append(node_id)
            for target in targets[node_id]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        if not include_unreachable and order:
            order = [node_id for node_id in order if self._feeds_viewer(node_id)]
        return order

    def _feeds_viewer(self, node_id: str) -> bool:
        viewer = self.viewer_node()
        if viewer is None:
            return True
        return node_id == viewer.id or self._reaches(node_id, viewer.id)

    # --- serialisation -------------------------------------------------------------------------------------
    def to_dict(self) -> dict:
        """A JSON-ready description (ids preserved, so undo and persistence round-trip)."""
        return {
            "version": 1,
            "counter": self._counter,
            "nodes": [{"id": n.id, "kind": n.kind, "x": n.x, "y": n.y, "params": dict(n.params)}
                      for n in self.nodes.values()],
            "links": [{"source": link.source, "target": link.target} for link in self.links],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CompositorGraph":
        """Rebuild a graph from `to_dict` output (unknown kinds / bad entries are skipped)."""
        graph = cls()
        for raw in data.get("nodes", ()):
            try:
                kind = str(raw["kind"])
                if kind not in NODE_KINDS:
                    continue
                node = GraphNode(str(raw["id"]), kind, float(raw.get("x", 0.0)), float(raw.get("y", 0.0)),
                                 default_params(kind))
                for spec in NODE_KINDS[kind].params:
                    if spec.name in raw.get("params", {}):
                        node.params[spec.name] = spec.clamp(float(raw["params"][spec.name]))
                graph.nodes[node.id] = node
            except (KeyError, TypeError, ValueError):
                continue
        for raw in data.get("links", ()):
            try:
                link = Link(str(raw["source"]), str(raw["target"]))
            except (KeyError, TypeError):
                continue
            if link.source in graph.nodes and link.target in graph.nodes:
                graph.links.append(link)
        graph._counter = max(int(data.get("counter", 0)), _max_suffix(graph.nodes))
        return graph

    def copy(self) -> "CompositorGraph":
        """An independent copy."""
        return CompositorGraph.from_dict(self.to_dict())


def _max_suffix(nodes: dict[str, GraphNode]) -> int:
    highest = 0
    for node_id in nodes:
        try:
            highest = max(highest, int(node_id.rsplit("-", 1)[-1]))
        except ValueError:
            continue
    return highest


__all__ = ["CompositorGraph", "GraphNode", "Link"]
