"""The compositor node clipboard: a versioned, strictly validated payload for copy/paste of nodes.

`selection_payload` extracts the selected, non-protected nodes of a graph plus the links between
them as a plain dict; `serialize_payload` renders one as canonical JSON (optionally behind
`TEXT_PREFIX` for the plain-text clipboard format) and `parse_selection_payload` reads it back,
rejecting anything malformed with `ValueError`.  The same validator (`validate_payload`) guards
`CompositorDocument.paste_nodes`, so a clipboard payload can never introduce unknown kinds, bad
parameters, protected nodes, dangling or duplicate links, self-links or cycles.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Iterable, Mapping

from .graph import CompositorGraph, sockets_compatible
from .nodes import NODE_KINDS

MIME_TYPE = "application/x-fractalchemy-compositor-nodes+json"
TEXT_PREFIX = "FRACTALCHEMY_COMPOSITOR_NODES:v1\n"

_PAYLOAD_VERSION = 1
_NODE_KEYS = frozenset({"id", "kind", "x", "y", "params", "title", "muted"})
_LINK_KEYS = frozenset({"source", "source_socket", "target", "target_socket"})
_NUMERIC_PARAMS = ("float", "int")


def selection_payload(graph: CompositorGraph, node_ids: Iterable[str]) -> dict | None:
    """The copyable payload for `node_ids`: existing, non-protected nodes in requested order plus internal links.

    Returns `None` when nothing is copyable.  Node entries carry deep copies of the graph node's
    parameters, position, `title_override` and muted flag; links include only the ones whose two
    endpoints are both included, in graph link order.
    """
    included: list[str] = []
    for node_id in node_ids:
        node = graph.nodes.get(node_id)
        if node is None or node.kind in ("input", "viewer") or not node.removable:
            continue
        if node_id not in included:
            included.append(node_id)
    if not included:
        return None
    inside = set(included)
    nodes = [{"id": node_id,
              "kind": graph.nodes[node_id].kind,
              "x": float(graph.nodes[node_id].x),
              "y": float(graph.nodes[node_id].y),
              "params": copy.deepcopy(graph.nodes[node_id].params),
              "title": graph.nodes[node_id].title_override,
              "muted": bool(graph.nodes[node_id].muted)}
             for node_id in included]
    links = [{"source": link.source, "source_socket": link.source_socket,
              "target": link.target, "target_socket": link.target_socket}
             for link in graph.links if link.source in inside and link.target in inside]
    return {"version": _PAYLOAD_VERSION, "nodes": nodes, "links": links}


def serialize_payload(payload: Mapping) -> str:
    """Validate `payload` and render it as canonical JSON (sorted keys, ASCII, tight separators)."""
    return json.dumps(validate_payload(payload), sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"))


def parse_selection_payload(text: str) -> dict:
    """Parse clipboard text into a normalized, deep-copied payload; `TEXT_PREFIX` is stripped when present.

    Raises:
        ValueError: For non-text, bad JSON, or any shape/validation failure.
    """
    if not isinstance(text, str):
        raise ValueError("the clipboard text is not a string")
    body = text[len(TEXT_PREFIX):] if text.startswith(TEXT_PREFIX) else text
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise ValueError(f"not compositor clipboard JSON: {exc}") from exc
    return validate_payload(payload)


def validate_payload(payload: Mapping) -> dict:
    """Deep-copy and normalize a payload, rejecting anything the paste path must refuse.

    Raises:
        ValueError: For a non-dict or extra/missing top-level keys, a version other than `1`, node
            or link entries with missing/extra keys, duplicate or empty ids, unknown or protected
            kinds, bad positions or parameters, dangling/self/duplicate/cyclic links, unknown
            sockets or incompatible socket types.  Nothing is mutated.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("the payload is not a mapping")
    top = dict(payload)
    if set(top) != {"version", "nodes", "links"}:
        raise ValueError(f"the payload has unexpected top-level keys: {sorted(top)}")
    version = top["version"]
    if isinstance(version, bool) or version != _PAYLOAD_VERSION:
        raise ValueError(f"unsupported payload version: {version!r}")
    nodes = top["nodes"]
    links = top["links"]
    if not isinstance(nodes, list):
        raise ValueError("the payload nodes are not a list")
    if not isinstance(links, list):
        raise ValueError("the payload links are not a list")

    normalized_nodes: list[dict] = []
    seen_ids: set[str] = set()
    for entry in nodes:
        normalized_nodes.append(_validate_node(entry, seen_ids))
    kinds = {node["id"]: node["kind"] for node in normalized_nodes}
    normalized_links: list[dict] = []
    target_sockets: set[tuple[str, str]] = set()
    for entry in links:
        normalized_links.append(_validate_link(entry, kinds, target_sockets))
    _reject_cycle(normalized_links)

    return {"version": _PAYLOAD_VERSION, "nodes": normalized_nodes, "links": normalized_links}


def _validate_node(entry: object, seen_ids: set[str]) -> dict:
    """Validate one node entry and return its deep-copied, fully-defaulted normalized form."""
    if not isinstance(entry, Mapping):
        raise ValueError(f"the node entry is not a mapping: {entry!r}")
    if set(entry) != _NODE_KEYS:
        raise ValueError(f"the node entry has unexpected keys: {sorted(entry)}")
    node_id = entry["id"]
    if not isinstance(node_id, str) or not node_id:
        raise ValueError(f"the node id is not a non-empty string: {node_id!r}")
    if node_id in seen_ids:
        raise ValueError(f"duplicate node id {node_id!r}")
    seen_ids.add(node_id)
    kind = entry["kind"]
    spec = NODE_KINDS.get(kind) if isinstance(kind, str) else None
    if spec is None:
        raise ValueError(f"unknown node kind: {kind!r}")
    if kind in ("input", "viewer"):
        raise ValueError(f"the protected node kind {kind!r} cannot be copied")
    title = entry["title"]
    if not isinstance(title, str):
        raise ValueError(f"the node title is not a string: {title!r}")
    if not isinstance(entry["muted"], bool):
        raise ValueError(f"the node muted flag is not a boolean: {entry['muted']!r}")
    x, y = entry["x"], entry["y"]
    for name, value in (("x", x), ("y", y)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"the node {name} is not a finite number: {value!r}")
    params = entry["params"]
    if not isinstance(params, Mapping):
        raise ValueError(f"the node params are not a mapping: {params!r}")
    known = {param.name: param for param in spec.params}
    normalized_params: dict = {}
    for key, value in params.items():
        if key not in known:
            raise ValueError(f"unknown parameter {key!r} for kind {kind!r}")
        _validate_param(known[key], value)
        normalized_params[key] = copy.deepcopy(value)
    for name, param in known.items():                     # missing keys fall back to the fresh-node default
        normalized_params.setdefault(name, copy.deepcopy(param.default))
    return {"id": node_id, "kind": kind, "x": float(x), "y": float(y),
            "params": normalized_params, "title": title, "muted": entry["muted"]}


def _validate_param(param, value: object) -> None:
    """Validate one parameter value against its spec (kind, choices and range)."""
    if param.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"parameter {param.name!r} is not a boolean: {value!r}")
    elif param.kind == "enum":
        if not isinstance(value, str) or value not in param.choices:
            raise ValueError(f"parameter {param.name!r} is not one of {param.choices}: {value!r}")
    elif param.kind == "color":
        if not _is_colour(value):
            raise ValueError(f"parameter {param.name!r} is not a #rrggbb/#rrggbbaa colour: {value!r}")
    elif param.kind in ("text", "file"):
        if not isinstance(value, str):
            raise ValueError(f"parameter {param.name!r} is not a string: {value!r}")
    elif param.kind in _NUMERIC_PARAMS:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"parameter {param.name!r} is not a finite number: {value!r}")
        if param.kind == "int" and not isinstance(value, int):
            raise ValueError(f"parameter {param.name!r} is not an integer: {value!r}")
        if not (float(param.minimum) <= float(value) <= float(param.maximum)):
            raise ValueError(f"parameter {param.name!r} is out of range [{param.minimum}, {param.maximum}]: "
                             f"{value!r}")
    else:
        raise ValueError(f"unknown parameter kind {param.kind!r}")


def _is_colour(value: object) -> bool:
    """Whether `value` is a `#rgb` / `#rgba` / `#rrggbb` / `#rrggbbaa` string."""
    if not isinstance(value, str) or not value.startswith("#") or len(value) not in (4, 5, 7, 9):
        return False
    try:
        int(value[1:], 16)
    except ValueError:
        return False
    return True


def _validate_link(entry: object, kinds: dict[str, str], target_sockets: set[tuple[str, str]]) -> dict:
    """Validate one link entry against the payload's nodes, kinds and sockets."""
    if not isinstance(entry, Mapping):
        raise ValueError(f"the link entry is not a mapping: {entry!r}")
    if set(entry) != _LINK_KEYS:
        raise ValueError(f"the link entry has unexpected keys: {sorted(entry)}")
    source, target = entry["source"], entry["target"]
    if not isinstance(source, str) or source not in kinds:
        raise ValueError(f"the link source {source!r} is not a payload node")
    if not isinstance(target, str) or target not in kinds:
        raise ValueError(f"the link target {target!r} is not a payload node")
    if source == target:
        raise ValueError(f"node {source!r} cannot feed itself")
    source_socket, target_socket = entry["source_socket"], entry["target_socket"]
    source_spec = _socket(kinds[source], "output", source_socket)
    target_spec = _socket(kinds[target], "input", target_socket)
    if not sockets_compatible(source_spec.type, target_spec.type):
        raise ValueError(f"a {source_spec.type} socket cannot feed a {target_spec.type} socket")
    pair = (target, target_socket)
    if pair in target_sockets:
        raise ValueError(f"the input socket {target!r}/{target_socket!r} is fed twice")
    target_sockets.add(pair)
    return {"source": source, "source_socket": source_socket, "target": target, "target_socket": target_socket}


def _socket(kind: str, direction: str, key: object):
    """One named socket spec of a kind; raises for unknown kinds, directions or keys."""
    spec = NODE_KINDS[kind]
    for socket in (spec.outputs if direction == "output" else spec.inputs):
        if socket.key == key:
            return socket
    raise ValueError(f"unknown {direction} socket {key!r} for kind {kind!r}")


def _reject_cycle(links: list[dict]) -> None:
    """Raise `ValueError` when the payload's links contain a cycle."""
    adjacency: dict[str, list[str]] = {}
    for link in links:
        adjacency.setdefault(link["source"], []).append(link["target"])
    state: dict[str, int] = {}                             # 1 visiting, 2 done

    def visit(node_id: str) -> None:
        state[node_id] = 1
        for next_id in adjacency.get(node_id, ()):
            if state.get(next_id) == 1:
                raise ValueError(f"the payload links contain a cycle through {next_id!r}")
            if state.get(next_id) is None:
                visit(next_id)
        state[node_id] = 2

    for node_id in list(adjacency):
        if state.get(node_id) is None:
            visit(node_id)


__all__ = ["MIME_TYPE", "TEXT_PREFIX", "selection_payload", "serialize_payload",
           "parse_selection_payload", "validate_payload"]
