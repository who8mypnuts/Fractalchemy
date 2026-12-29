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

from dataclasses import dataclass, field
from typing import Iterable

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
        """A JSON-ready node entry; ``muted`` is written only when true (graph schema v2)."""
        data = {
            "id": self.id,
            "kind": self.kind,
            "x": self.x,
            "y": self.y,
            "params": dict(self.params),
            "title": self.title_override,
        }
        if self.muted:
            data["muted"] = True
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "GraphNode":
        """Rebuild a node from a serialised entry; missing ``muted`` defaults to false."""
        if not isinstance(data, dict):
            raise TypeError("node entry must be a mapping")
        raw_params = data.get("params", {})
        params = dict(raw_params) if isinstance(raw_params, dict) else {}
        return cls(
            str(data["id"]),
            str(data["kind"]),
            float(data.get("x", 0.0)),
            float(data.get("y", 0.0)),
            params,
            str(data.get("title", "") or ""),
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
        """A JSON-ready description (ids preserved, so undo and persistence round-trip)."""
        return {
            "version": 2,
            "counter": self._counter,
            "nodes": [n.to_dict() for n in self.nodes.values()],
            "links": [{"source": link.source, "target": link.target,
                       "source_socket": link.source_socket, "target_socket": link.target_socket}
                      for link in self.links],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CompositorGraph":
        """Rebuild a graph from `to_dict` output (v1 graphs are migrated; bad entries skipped)."""
        version = int(data.get("version", 1) or 1)
        graph = cls()
        for raw in data.get("nodes", ()):
            try:
                kind = str(raw["kind"])
                if kind not in NODE_KINDS:
                    continue
                node = GraphNode.from_dict(raw)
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
        for raw in data.get("links", ()):
            try:
                link = cls._link_from_dict(raw, version, graph)
            except (KeyError, TypeError, ValueError):
                continue
            if link.source in graph.nodes and link.target in graph.nodes:
                graph.links.append(link)
        graph._counter = max(int(data.get("counter", 0)), _max_suffix(graph.nodes))
        return graph

    @staticmethod
    def _link_from_dict(raw: dict, version: int, graph: "CompositorGraph") -> Link:
        """One serialised link, mapping v1 (socketless) links onto the primary image sockets."""
        source, target = str(raw["source"]), str(raw["target"])
        if version >= 2 and "source_socket" in raw and "target_socket" in raw:
            return Link(source, target, str(raw["source_socket"]), str(raw["target_socket"]))
        source_node, target_node = graph.nodes.get(source), graph.nodes.get(target)
        source_socket = source_node.outputs[0].key if source_node is not None and source_node.outputs else "output"
        target_socket = target_node.inputs[0].key if target_node is not None and target_node.inputs else "input"
        return Link(source, target, source_socket, target_socket)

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


__all__ = ["CompositorGraph", "GraphNode", "Link", "sockets_compatible"]
