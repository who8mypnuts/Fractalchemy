"""The compositor graph: nodes, typed links, validation and topological order — plain Python, no Qt.

A node kind declares typed sockets (`nodes.SocketSpec`); a link names both the output socket it leaves
and the input socket it enters, so a node can take several inputs (a foreground, a background and a
matte) and publish several outputs (an image and its matte).  Each *input socket* accepts one link;
connecting to an occupied socket replaces it.  Cycles are refused at `connect` time, not merely flagged.

The legacy node-level helpers (`connect(source, target)`, `incoming(target)`, `source_of(target)`,
`disconnect(target)`) keep working by defaulting to a node's first input / first output, which for the
1-in / 1-out image nodes is the familiar ``input`` / ``output`` pair.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from .nodes import NODE_KINDS, NodeKind, SocketSpec, SocketType, default_params, parse_colour, required_inputs


@dataclass
class GraphNode:
    """One node of the graph.

    Attributes:
        id: Stable identifier within the graph.
        kind: One of `nodes.NODE_KINDS`.
        x: Canvas x of the node's top-left corner (world coordinates).
        y: Canvas y of the node's top-left corner.
        params: Editable parameter values (input / viewer: empty).
        title_override: Text shown in the header instead of the kind's title (viewers only).
        muted: Whether the node is muted (bypassed for single-image nodes, safe defaults otherwise).
    """
    id: str
    kind: str
    x: float = 0.0
    y: float = 0.0
    params: dict = field(default_factory=dict)
    title_override: str = ""
    muted: bool = False

    @property
    def spec(self) -> NodeKind:
        """The node kind's declaration (a safe fallback for unknown kinds)."""
        return NODE_KINDS.get(self.kind, NODE_KINDS["exposure"])

    @property
    def title(self) -> str:
        """The node header text."""
        return self.title_override or self.spec.title

    @property
    def removable(self) -> bool:
        """Whether the user may delete this node."""
        return self.spec.removable

    @property
    def inputs(self) -> tuple[SocketSpec, ...]:
        """The input sockets of this node's kind."""
        return self.spec.inputs

    @property
    def outputs(self) -> tuple[SocketSpec, ...]:
        """The output sockets of this node's kind."""
        return self.spec.outputs

    def copy(self) -> "GraphNode":
        """An independent copy (id included)."""
        return GraphNode(self.id, self.kind, self.x, self.y, dict(self.params), self.title_override, self.muted)

    def to_dict(self) -> dict:
        """A JSON-ready node entry (graph schema v3; ``title``/``muted`` always present)."""
        return {
            "id": self.id,
            "kind": self.kind,
            "x": self.x,
            "y": self.y,
            "params": dict(self.params),
            "title": self.title_override,
            "muted": bool(self.muted),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "GraphNode":
        """Rebuild a node from a serialised entry tolerantly (missing title/muted default empty/false)."""
        if not isinstance(data, dict):
            raise TypeError("node entry must be a mapping")
        raw_params = data.get("params", {})
        params = dict(raw_params) if isinstance(raw_params, dict) else {}
        x = _finite_coordinate(data.get("x", 0.0), "node x")
        y = _finite_coordinate(data.get("y", 0.0), "node y")
        if "title" in data:
            title = data["title"] if isinstance(data["title"], str) else ""
        elif "title_override" in data:
            title = data["title_override"] if isinstance(data["title_override"], str) else ""
        else:
            title = ""
        return cls(
            str(data["id"]),
            str(data["kind"]),
            float(x),
            float(y),
            params,
            title,
            bool(data.get("muted", False)),
        )


@dataclass(frozen=True)
class Link:
    """A wire: the ``source_socket`` output of `source` feeds the ``target_socket`` input of `target`.

    `source_socket` / `target_socket` default to the legacy single image pair, so two-argument links
    written by older code (and serialised v1 graphs) still describe the same wire.
    """
    source: str
    target: str
    source_socket: str = "output"
    target_socket: str = "input"


#: Conversions a wire may perform implicitly.  Everything is lossless-ish or a documented widening;
#: collapsing a field into a single constant colour is *not* implicit (connect a Color node instead).
_CONVERSIONS: dict[SocketType, frozenset[SocketType]] = {
    SocketType.IMAGE: frozenset({SocketType.MASK, SocketType.SCALAR, SocketType.DEPTH, SocketType.VECTOR}),
    SocketType.MASK: frozenset({SocketType.IMAGE, SocketType.SCALAR, SocketType.DEPTH}),
    SocketType.SCALAR: frozenset({SocketType.IMAGE, SocketType.MASK, SocketType.DEPTH}),
    SocketType.DEPTH: frozenset({SocketType.IMAGE, SocketType.MASK, SocketType.SCALAR}),
    SocketType.VECTOR: frozenset({SocketType.IMAGE, SocketType.MASK, SocketType.SCALAR, SocketType.DEPTH}),
    SocketType.COLOR: frozenset({SocketType.IMAGE, SocketType.MASK, SocketType.SCALAR, SocketType.DEPTH,
                                 SocketType.VECTOR}),
}


def sockets_compatible(source: SocketType, target: SocketType) -> bool:
    """Whether a wire may carry `source` into a `target` socket (identity or a safe conversion)."""
    return source is target or target in _CONVERSIONS.get(source, frozenset())


def _type_name(socket_type: SocketType) -> str:
    return {"image": "Image", "mask": "Mask", "scalar": "Value", "depth": "Depth", "vector": "Vector",
            "color": "Colour"}.get(str(socket_type), str(socket_type))


class CompositorGraph:
    """The node graph (see the module docstring)."""

    def __init__(self, nodes: Iterable[GraphNode] | None = None, links: Iterable[Link] | None = None):
        self.nodes: dict[str, GraphNode] = {}
        for node in nodes or ():
            self.nodes[node.id] = node
        self.links: list[Link] = list(links or ())
        self._counter = 0
        self.title = ""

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

    def add_node(self, kind: str, x: float, y: float, params: dict | None = None) -> GraphNode:
        """Add a node of `kind` at (x, y); extra `params` override the defaults."""
        if kind not in NODE_KINDS:
            raise ValueError(f"unknown node kind {kind!r}")
        node = GraphNode(self._new_id(kind), kind, float(x), float(y), default_params(kind))
        if params:
            for spec in NODE_KINDS[kind].params:
                if spec.name in params:
                    node.params[spec.name] = spec.clamp(params[spec.name])
        self.nodes[node.id] = node
        return node

    # --- lookups -------------------------------------------------------------------------------------------
    def input_node(self) -> GraphNode | None:
        """The one input node, if present."""
        return next((node for node in self.nodes.values() if node.kind == "input"), None)

    def viewer_nodes(self) -> list[GraphNode]:
        """Every Output (viewer) node, in insertion order."""
        return [node for node in self.nodes.values() if node.kind == "viewer"]

    def viewer_node(self) -> GraphNode | None:
        """The primary Output (viewer) node, if present."""
        return next((node for node in self.nodes.values() if node.kind == "viewer"), None)

    def node_named(self, node_id: str) -> GraphNode | None:
        """The node with `node_id`, if present."""
        return self.nodes.get(node_id)

    def primary_input(self, node_or_id: str | GraphNode) -> SocketSpec | None:
        """The node's first input socket (the one the legacy node-level API uses)."""
        node = self.nodes.get(node_or_id) if isinstance(node_or_id, str) else node_or_id
        if node is None or not node.inputs:
            return None
        return node.inputs[0]

    def primary_output(self, node_or_id: str | GraphNode) -> SocketSpec | None:
        """The node's first output socket."""
        node = self.nodes.get(node_or_id) if isinstance(node_or_id, str) else node_or_id
        if node is None or not node.outputs:
            return None
        return node.outputs[0]

    def input_socket(self, node_id: str, key: str) -> SocketSpec | None:
        """The input socket `key` of `node_id`, if declared."""
        node = self.nodes.get(node_id)
        return node.spec.input(key) if node is not None else None

    def output_socket(self, node_id: str, key: str) -> SocketSpec | None:
        """The output socket `key` of `node_id`, if declared."""
        node = self.nodes.get(node_id)
        return node.spec.output(key) if node is not None else None

    def incoming(self, target: str, socket: str | None = None) -> Link | None:
        """The link feeding `target`'s `socket` (the first input when `socket` is omitted)."""
        if socket is None:
            spec = self.primary_input(target)
            if spec is None:
                return next((link for link in self.links if link.target == target), None)
            socket = spec.key
        return next((link for link in self.links if link.target == target and link.target_socket == socket), None)

    def incoming_links(self, target: str) -> dict[str, Link]:
        """Every incoming link of `target`, keyed by target socket."""
        return {link.target_socket: link for link in self.links if link.target == target}

    def outgoing_links(self, source: str) -> list[Link]:
        """Every link leaving `source` (all sockets)."""
        return [link for link in self.links if link.source == source]

    def source_of(self, target: str, socket: str | None = None) -> str | None:
        """The id of the node feeding `target`'s `socket`, if any."""
        link = self.incoming(target, socket)
        return link.source if link is not None else None

    def value_source(self, target: str, socket: str) -> tuple[str, str] | None:
        """The (node id, output socket) pair feeding `target`'s `socket`, if any."""
        link = self.incoming(target, socket)
        return (link.source, link.source_socket) if link is not None else None

    # --- editing -------------------------------------------------------------------------------------------
    def set_param(self, node_id: str, name: str, value) -> bool:
        """Set one parameter (coerced by its spec); returns whether it changed."""
        node = self.nodes.get(node_id)
        if node is None:
            return False
        for spec in node.spec.params:
            if spec.name != name:
                continue
            if spec.kind == "enum" and str(value) not in spec.choices:
                return False
            if spec.kind == "color" and not parse_colour(value, ""):
                return False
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
        """Remove a node and every link touching it.

        Raises:
            ValueError: For the Input node, or for the last remaining Output node.
        """
        node = self.nodes.get(node_id)
        if node is None:
            return False
        if node.kind == "viewer":
            if len(self.viewer_nodes()) <= 1:
                raise ValueError("the Output node cannot be removed")
        elif not node.removable:
            raise ValueError(f"the {node.title} node cannot be removed")
        del self.nodes[node_id]
        self.links = [link for link in self.links if link.source != node_id and link.target != node_id]
        return True

    def connect(self, source: str, target: str, source_socket: str | None = None,
                target_socket: str | None = None) -> bool:
        """Wire one output socket to one input socket, replacing that socket's previous link.

        Args:
            source: The feeding node id.
            target: The receiving node id.
            source_socket: Output socket key; the first output when omitted.
            target_socket: Input socket key; the first input when omitted.

        Raises:
            ValueError: For unknown nodes or sockets, a self-link, an incompatible pair of socket
                types, or a link that would create a cycle.
        """
        if source == target:
            raise ValueError("a node cannot feed itself")
        if source not in self.nodes or target not in self.nodes:
            raise ValueError("connecting unknown nodes")
        source_node, target_node = self.nodes[source], self.nodes[target]
        if not source_node.outputs:
            raise ValueError(f"the {source_node.title} node has no output")
        if not target_node.inputs:
            raise ValueError(f"the {target_node.title} node has no input")

        out_spec = self.output_socket(source, source_socket) if source_socket else self.primary_output(source_node)
        in_spec = self.input_socket(target, target_socket) if target_socket else self.primary_input(target_node)
        if out_spec is None:
            raise ValueError(f"the {source_node.title} node has no {source_socket!r} output")
        if in_spec is None:
            raise ValueError(f"the {target_node.title} node has no {target_socket!r} input")
        if not sockets_compatible(out_spec.type, in_spec.type):
            raise ValueError(f"cannot connect a {_type_name(out_spec.type)} output to a "
                             f"{_type_name(in_spec.type)} input")

        if self._reaches(target, source):
            raise ValueError("that connection would create a cycle")
        if any(link.source == source and link.source_socket == out_spec.key
               and link.target == target and link.target_socket == in_spec.key for link in self.links):
            return False
        self.links = [link for link in self.links
                      if not (link.target == target and link.target_socket == in_spec.key)]
        self.links.append(Link(source, target, out_spec.key, in_spec.key))
        return True

    def disconnect(self, target: str, socket: str | None = None) -> bool:
        """Remove the link feeding `target`'s `socket` (all of them when `socket` is omitted).

        With no socket, a node-level call removes every link entering the node, which is what the
        single-input nodes of the legacy API expect.
        """
        before = len(self.links)
        if socket is None:
            self.links = [link for link in self.links if link.target != target]
        else:
            self.links = [link for link in self.links if not (link.target == target and link.target_socket == socket)]
        return len(self.links) != before

    def remove_link(self, link: Link) -> bool:
        """Remove exactly this link, if present."""
        if link not in self.links:
            return False
        self.links.remove(link)
        return True

    def insert_on_link(self, link: Link, kind: str, x: float, y: float) -> GraphNode | None:
        """Split `link` with a new single-image node: `source → new → target`.

        Raises:
            ValueError: For a stale link, a kind that cannot be spliced, or a splice that would cycle.
        """
        if kind not in NODE_KINDS:
            raise ValueError(f"unknown node kind {kind!r}")
        if not NODE_KINDS[kind].splices_into_a_wire:
            raise ValueError(f"the {NODE_KINDS[kind].title} node cannot be inserted")
        self._check_splice(link)
        node = self.add_node(kind, x, y)
        try:
            self._splice(link, node.id)
        except ValueError:
            del self.nodes[node.id]
            raise
        return node

    def splice_on_link(self, link: Link, node_id: str) -> bool:
        """Insert an existing, still unwired single-image node into `link`.

        Raises:
            ValueError: For a stale link, a protected / unspliceable node, a node that already has an
                input, or a cycle.
        """
        node = self.nodes.get(node_id)
        if node is None or not node.removable:
            raise ValueError(f"the {node.title if node is not None else 'unknown'} node cannot be inserted")
        if not node.spec.splices_into_a_wire:
            raise ValueError(f"the {node.title} node cannot be inserted into a wire")
        if self.incoming(node_id) is not None:
            raise ValueError(f"the {node.title} node already has an input")
        self._check_splice(link, node_id)
        self._splice(link, node_id)
        return True

    def _check_splice(self, link: Link, node_id: str | None = None) -> None:
        """Refuse a splice before anything is mutated, so a failed edit leaves the graph untouched."""
        if link not in self.links:
            raise ValueError("that link no longer exists")
        source, target = self.nodes.get(link.source), self.nodes.get(link.target)
        if source is None or target is None:
            raise ValueError("that link points at a missing node")
        if not source.outputs:
            raise ValueError(f"the {source.title} node has no output")
        if not target.inputs:
            raise ValueError(f"the {target.title} node has no input")
        if node_id is not None:
            if node_id in (link.source, link.target):
                raise ValueError("a node cannot be inserted into its own link")
            if self._reaches(node_id, link.source) or self._reaches(link.target, node_id):
                raise ValueError("that connection would create a cycle")

    def _splice(self, link: Link, node_id: str) -> None:
        """Replace `link` with `link.source → node_id → link.target`, preserving both sockets."""
        spec = self.nodes[node_id].spec
        self.remove_link(link)
        self.connect(link.source, node_id, link.source_socket, spec.inputs[0].key)
        self.connect(node_id, link.target, spec.outputs[0].key, link.target_socket)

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
        viewers = self.viewer_nodes()
        if not inputs:
            problems.append("the graph has no Input node")
        if len(inputs) > 1:
            problems.append("the graph has more than one Input node")
        if not viewers:
            problems.append("the graph has no Output node")
        for link in self.links:
            if link.source not in self.nodes or link.target not in self.nodes:
                problems.append("a link points at a missing node")
                break
        if self._has_cycle():
            problems.append("the graph contains a cycle")
        for node in self.nodes.values():
            if node.kind == "input":
                continue
            missing = [key for key in required_inputs(node.kind, node.params)
                       if self.incoming(node.id, key) is None]
            if missing:
                for key in missing:
                    problems.append(f"the {node.title} node has no input on socket '{key}' ({node.id})")
            elif node.kind != "viewer" and not self._feeds_viewer(node.id):
                problems.append(f"the {node.title} node does not feed the Output node")
        return problems

    def _has_cycle(self) -> bool:
        if not self.nodes:
            return False
        return len(self._topological(include_unreachable=True)) != len(self.nodes)

    def topological_order(self) -> list[str]:
        """Node ids from source to sink (only the nodes that can reach a viewer or are inputs)."""
        return self._topological(include_unreachable=False)

    def _topological(self, include_unreachable: bool) -> list[str]:
        indegree = {node_id: 0 for node_id in self.nodes}
        targets: dict[str, list[tuple[str, str]]] = {node_id: [] for node_id in self.nodes}
        for link in self.links:                      # count each connected *socket* once
            if link.source in indegree and link.target in indegree:
                indegree[link.target] += 1
                targets[link.source].append((link.target, link.target_socket))
        ready = [node_id for node_id, degree in indegree.items() if degree == 0]
        order: list[str] = []
        while ready:
            node_id = ready.pop(0)
            order.append(node_id)
            for target, _socket in targets[node_id]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        if not include_unreachable and order:
            order = [node_id for node_id in order if self._feeds_viewer(node_id)]
        return order

    def ancestors(self, node_id: str) -> list[str]:
        """Every node that `node_id` (transitively) depends on, in evaluation order."""
        wanted: set[str] = set()
        stack = [node_id]
        while stack:
            current = stack.pop()
            if current in wanted:
                continue
            wanted.add(current)
            stack.extend(link.source for link in self.links if link.target == current)
        return [node for node in self._topological(include_unreachable=True) if node in wanted]

    def _feeds_viewer(self, node_id: str) -> bool:
        viewers = self.viewer_nodes()
        if not viewers:
            return True
        return any(node_id == viewer.id or self._reaches(node_id, viewer.id) for viewer in viewers)

    # --- serialisation -------------------------------------------------------------------------------------
    def to_dict(self) -> dict:
        """A JSON-ready description (schema v3; ids preserved so undo and persistence round-trip)."""
        return {
            "version": 3,
            "counter": self._counter,
            "title": self.title,
            "nodes": [n.to_dict() for n in self.nodes.values()],
            "links": [{"source": link.source, "target": link.target,
                       "source_socket": link.source_socket, "target_socket": link.target_socket}
                      for link in self.links],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CompositorGraph":
        """Rebuild a graph tolerantly from v1/v2/v3 data (bad entries skipped; unknown fields ignored)."""
        if not isinstance(data, dict):
            raise TypeError("graph entry must be a mapping")
        raw_version = data.get("version", 1)
        if isinstance(raw_version, bool):
            version = 1
        else:
            try:
                version = int(raw_version or 1)
            except (TypeError, ValueError):
                version = 1
        graph = cls()
        raw_title = data.get("title", "")
        graph.title = raw_title if isinstance(raw_title, str) else ""
        raw_nodes = data.get("nodes", ())
        for raw in raw_nodes if isinstance(raw_nodes, (list, tuple)) else ():
            if not isinstance(raw, dict):
                continue
            try:
                kind = raw["kind"]
                if not isinstance(kind, str) or kind not in NODE_KINDS:
                    continue
                node = GraphNode.from_dict(raw)
                if not node.id or node.id in graph.nodes:
                    continue
                node.kind = kind
                node.params = default_params(kind)
                raw_params = raw.get("params", {})
                if isinstance(raw_params, dict):
                    for spec in NODE_KINDS[kind].params:
                        if spec.name in raw_params:
                            node.params[spec.name] = spec.clamp(raw_params[spec.name])
                graph.nodes[node.id] = node
            except (KeyError, TypeError, ValueError):
                continue
        raw_links = data.get("links", ())
        for raw in raw_links if isinstance(raw_links, (list, tuple)) else ():
            try:
                link = cls._link_from_dict(raw, version, graph)
            except (KeyError, TypeError, ValueError):
                continue
            if link.source in graph.nodes and link.target in graph.nodes:
                graph.links.append(link)
        raw_counter = data.get("counter", 0)
        try:
            counter = 0 if isinstance(raw_counter, bool) else int(raw_counter)
        except (TypeError, ValueError):
            counter = 0
        graph._counter = max(0, counter, _max_suffix(graph.nodes))
        return graph

    @staticmethod
    def _link_from_dict(raw: dict, version: int, graph: "CompositorGraph") -> Link:
        """One serialised link, mapping v1 (socketless) links onto the primary image sockets."""
        if not isinstance(raw, dict):
            raise TypeError("link entry must be a mapping")
        source, target = raw["source"], raw["target"]
        if not isinstance(source, str) or not isinstance(target, str) or not source or not target:
            raise ValueError("link endpoints must be non-empty strings")
        if version >= 2 and "source_socket" in raw and "target_socket" in raw:
            source_socket, target_socket = raw["source_socket"], raw["target_socket"]
            if not isinstance(source_socket, str) or not isinstance(target_socket, str):
                raise ValueError("link sockets must be strings")
            return Link(source, target, source_socket, target_socket)
        for key in ("source_socket", "target_socket"):
            if key in raw and not isinstance(raw[key], str):
                raise ValueError("link sockets must be strings")
        source_node, target_node = graph.nodes.get(source), graph.nodes.get(target)
        source_socket = source_node.outputs[0].key if source_node is not None and source_node.outputs else "output"
        target_socket = target_node.inputs[0].key if target_node is not None and target_node.inputs else "input"
        return Link(source, target, source_socket, target_socket)

    def copy(self) -> "CompositorGraph":
        """An independent copy."""
        return CompositorGraph.from_dict(self.to_dict())


def _finite_coordinate(value: Any, name: str) -> int | float:
    """A finite int/float coordinate (bool rejected) for the tolerant reader."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{name} must be a finite number")
    return value


def _max_suffix(nodes: dict[str, GraphNode]) -> int:
    highest = 0
    for node_id in nodes:
        try:
            highest = max(highest, int(node_id.rsplit("-", 1)[-1]))
        except ValueError:
            continue
    return highest


_GRAPH_KEYS = frozenset({"version", "counter", "title", "nodes", "links"})
_NODE_KEYS = frozenset({"id", "kind", "x", "y", "params", "title", "muted"})
_LINK_KEYS = frozenset({"source", "target", "source_socket", "target_socket"})


def _strict_param_value(spec, value: Any) -> Any:
    """Validate one present v3 param value strictly (no clamping or silent coercion)."""
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"parameter {spec.name!r} must be a bool")
        return value
    if spec.kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"parameter {spec.name!r} must be an integer")
        if value < spec.minimum or value > spec.maximum:
            raise ValueError(f"parameter {spec.name!r} is outside [{spec.minimum}, {spec.maximum}]")
        return value
    if spec.kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"parameter {spec.name!r} must be a finite number")
        if value < spec.minimum or value > spec.maximum:
            raise ValueError(f"parameter {spec.name!r} is outside [{spec.minimum}, {spec.maximum}]")
        return float(value)
    if spec.kind == "enum":
        if not isinstance(value, str) or value not in spec.choices:
            raise ValueError(f"parameter {spec.name!r} must be one of {spec.choices}")
        return value
    if spec.kind == "color":
        if not isinstance(value, str):
            raise ValueError(f"parameter {spec.name!r} must be a colour hex string")
        normalised = parse_colour(value, "")
        if not normalised:
            raise ValueError(f"parameter {spec.name!r} must be a valid colour hex string")
        return normalised
    if spec.kind in ("text", "file"):
        if not isinstance(value, str):
            raise ValueError(f"parameter {spec.name!r} must be a string")
        return value
    raise ValueError(f"parameter {spec.name!r} has an unsupported kind {spec.kind!r}")


def _strict_node(raw: Any, seen_ids: set[str]) -> GraphNode:
    """Validate and rebuild one exact v3 node entry."""
    if not isinstance(raw, dict):
        raise ValueError("node entry must be a JSON object")
    if set(raw) != _NODE_KEYS:
        raise ValueError(f"node keys must be exactly {sorted(_NODE_KEYS)}")
    node_id = raw["id"]
    if not isinstance(node_id, str) or not node_id:
        raise ValueError("node id must be a non-empty string")
    if node_id in seen_ids:
        raise ValueError(f"duplicate node id {node_id!r}")
    kind = raw["kind"]
    if not isinstance(kind, str) or kind not in NODE_KINDS:
        raise ValueError(f"unknown node kind {kind!r}")
    x = _finite_coordinate(raw["x"], "node x")
    y = _finite_coordinate(raw["y"], "node y")
    raw_params = raw["params"]
    if not isinstance(raw_params, dict):
        raise ValueError(f"params of node {node_id!r} must be an object")
    declared = {spec.name: spec for spec in NODE_KINDS[kind].params}
    unknown = set(raw_params) - set(declared)
    if unknown:
        raise ValueError(f"unknown parameter(s) {sorted(unknown)} for node {node_id!r}")
    params = default_params(kind)
    for name, value in raw_params.items():
        params[name] = _strict_param_value(declared[name], value)
    title = raw["title"]
    if not isinstance(title, str):
        raise ValueError(f"title of node {node_id!r} must be a string")
    muted = raw["muted"]
    if not isinstance(muted, bool):
        raise ValueError(f"muted of node {node_id!r} must be a bool")
    seen_ids.add(node_id)
    return GraphNode(node_id, kind, x, y, params, title, muted)


def parse_graph_strict(data_or_json: dict | str) -> CompositorGraph:
    """Parse an exact schema-v3 graph strictly (for imports, effects and embedded graphs).

    Connectivity is intentionally *not* checked here (`CompositorGraph.validate()` does that for
    callers that need a runnable graph). Malformed input raises ``ValueError`` without returning a
    partial graph; the input mapping/list is never mutated and the returned graph is independent.
    """
    if isinstance(data_or_json, str):
        try:
            data = json.loads(data_or_json)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid graph JSON: {exc}") from exc
    else:
        data = data_or_json
    if not isinstance(data, dict):
        raise ValueError("graph must be a JSON object")
    if set(data) != _GRAPH_KEYS:
        missing = sorted(_GRAPH_KEYS - set(data))
        extra = sorted(set(data) - _GRAPH_KEYS)
        raise ValueError(f"graph keys must be exactly {sorted(_GRAPH_KEYS)}; missing={missing}, extra={extra}")
    version = data["version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != 3:
        raise ValueError("graph version must be integer 3")
    counter = data["counter"]
    if isinstance(counter, bool) or not isinstance(counter, int) or counter < 0:
        raise ValueError("graph counter must be a non-negative integer")
    title = data["title"]
    if not isinstance(title, str):
        raise ValueError("graph title must be a string")
    raw_nodes, raw_links = data["nodes"], data["links"]
    if not isinstance(raw_nodes, list) or not isinstance(raw_links, list):
        raise ValueError("graph nodes and links must be lists")

    graph = CompositorGraph()
    graph.title = title
    seen_ids: set[str] = set()
    for raw in raw_nodes:
        node = _strict_node(raw, seen_ids)
        graph.nodes[node.id] = node
    for raw in raw_links:
        if not isinstance(raw, dict):
            raise ValueError("link entry must be a JSON object")
        if set(raw) != _LINK_KEYS:
            raise ValueError(f"link keys must be exactly {sorted(_LINK_KEYS)}")
        source, target = raw["source"], raw["target"]
        source_socket, target_socket = raw["source_socket"], raw["target_socket"]
        if not all(isinstance(value, str) for value in (source, target, source_socket, target_socket)):
            raise ValueError("link source, target and socket keys must be strings")
        if source not in graph.nodes or target not in graph.nodes:
            raise ValueError(f"link points at a missing node ({source!r} -> {target!r})")
        if source == target:
            raise ValueError(f"self-link on node {source!r}")
        source_node, target_node = graph.nodes[source], graph.nodes[target]
        output_spec = source_node.spec.output(source_socket)
        input_spec = target_node.spec.input(target_socket)
        if output_spec is None:
            raise ValueError(f"node {source!r} has no output socket {source_socket!r}")
        if input_spec is None:
            raise ValueError(f"node {target!r} has no input socket {target_socket!r}")
        if not sockets_compatible(output_spec.type, input_spec.type):
            raise ValueError(f"incompatible link sockets {source_socket!r} -> {target_socket!r}")
        if any(link.source == source and link.source_socket == source_socket
               and link.target == target and link.target_socket == target_socket for link in graph.links):
            raise ValueError(f"duplicate link {source!r}:{source_socket} -> {target!r}:{target_socket}")
        if any(link.target == target and link.target_socket == target_socket for link in graph.links):
            raise ValueError(f"duplicate target socket {target!r}:{target_socket}")
        if graph._reaches(target, source):
            raise ValueError(f"link {source!r} -> {target!r} would create a cycle")
        graph.links.append(Link(source, target, source_socket, target_socket))
    graph._counter = counter
    return graph


__all__ = ["CompositorGraph", "GraphNode", "Link", "parse_graph_strict", "sockets_compatible"]
