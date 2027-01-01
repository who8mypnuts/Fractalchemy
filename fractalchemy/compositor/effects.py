"""Reusable effect fragments: strict serialisable node snippets and extract/apply operations.

An effect fragment is an exact schema-v1 JSON object carrying a small graph whose boundaries are two
fixed virtual nodes (``__input__`` / ``__output__``).  Fragments are validated structurally before
they can be extracted, loaded or applied; applying one clones its real nodes with fresh graph ids in
place of a single image link.
"""

from __future__ import annotations

import copy
import importlib.resources
import json
import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .graph import GraphNode, Link, _strict_node, sockets_compatible
from .nodes import NODE_KINDS, NodeKind, SocketSpec, SocketType

EFFECT_FORMAT = "fractalchemy-compositor-effect"
EFFECT_FORMAT_VERSION = 1
EFFECT_EXTENSION = ".fxe.json"

VIRTUAL_INPUT_ID = "__input__"
VIRTUAL_OUTPUT_ID = "__output__"
VIRTUAL_INPUT_KIND = "__effect_input__"
VIRTUAL_OUTPUT_KIND = "__effect_output__"

_VIRTUAL_SPECS: dict[str, NodeKind] = {
    VIRTUAL_INPUT_KIND: NodeKind(VIRTUAL_INPUT_KIND, "Input", "Effect", (),
                                 outputs=(SocketSpec("output", "Image", SocketType.IMAGE),)),
    VIRTUAL_OUTPUT_KIND: NodeKind(VIRTUAL_OUTPUT_KIND, "Output", "Effect", (),
                                  inputs=(SocketSpec("input", "Image", SocketType.IMAGE),)),
}
_VIRTUAL_IDS = frozenset({VIRTUAL_INPUT_ID, VIRTUAL_OUTPUT_ID})
_VIRTUAL_KINDS = frozenset({VIRTUAL_INPUT_KIND, VIRTUAL_OUTPUT_KIND})
_TOP_KEYS = frozenset({"format", "version", "name", "title", "description", "nodes", "links"})
_NODE_KEYS = frozenset({"id", "kind", "x", "y", "params", "title", "muted"})
_LINK_KEYS = frozenset({"source", "target", "source_socket", "target_socket"})


def _spec_for_kind(kind: str) -> NodeKind | None:
    return _VIRTUAL_SPECS.get(kind) or NODE_KINDS.get(kind)


def _finite_coordinate(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))


@dataclass
class EffectFragment:
    """A validated-in-spirit reusable node snippet (use `from_dict` / `validate` for strict checks)."""

    name: str
    title: str
    description: str = ""
    nodes: list[GraphNode] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)

    @property
    def format(self) -> str:
        return EFFECT_FORMAT

    @property
    def version(self) -> int:
        return EFFECT_FORMAT_VERSION

    def to_dict(self) -> dict:
        """A fresh JSON-ready fragment object (schema v1; nodes/links copied)."""
        return {
            "format": EFFECT_FORMAT,
            "version": EFFECT_FORMAT_VERSION,
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "nodes": [node.to_dict() for node in self.nodes],
            "links": [{"source": link.source, "target": link.target,
                       "source_socket": link.source_socket, "target_socket": link.target_socket}
                      for link in self.links],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "EffectFragment":
        """Strictly validate and rebuild a fragment from its JSON mapping."""
        if not isinstance(data, dict):
            raise ValueError("effect fragment must be a JSON object")
        problems = _validate_effect_data(data)
        if problems:
            raise ValueError("; ".join(problems))
        nodes: list[GraphNode] = []
        for raw in data["nodes"]:
            if raw["kind"] == VIRTUAL_INPUT_KIND:
                nodes.append(GraphNode(VIRTUAL_INPUT_ID, VIRTUAL_INPUT_KIND, float(raw["x"]), float(raw["y"]),
                                       {}, "Input", False))
            elif raw["kind"] == VIRTUAL_OUTPUT_KIND:
                nodes.append(GraphNode(VIRTUAL_OUTPUT_ID, VIRTUAL_OUTPUT_KIND, float(raw["x"]), float(raw["y"]),
                                       {}, "Output", False))
            else:
                nodes.append(_strict_node(raw, set()))
        links = [Link(raw["source"], raw["target"], raw["source_socket"], raw["target_socket"])
                 for raw in data["links"]]
        return cls(data["name"], data["title"], data["description"], nodes, links)

    def validate(self) -> list[str]:
        """Every structural problem with this fragment (an empty list means valid)."""
        try:
            data = self.to_dict()
        except Exception as exc:  # malformed direct construction
            return [str(exc)]
        return _validate_effect_data(data)

    def copy(self) -> "EffectFragment":
        """An independent copy."""
        return EffectFragment.from_dict(self.to_dict())


def _validate_virtual(raw: dict, expected_id: str, expected_kind: str, title: str) -> list[str]:
    problems: list[str] = []
    if raw["id"] != expected_id:
        problems.append(f"virtual boundary node {expected_kind!r} must have id {expected_id!r}")
    if raw["kind"] != expected_kind:
        problems.append(f"virtual boundary node {expected_id!r} must have kind {expected_kind!r}")
    if not _finite_coordinate(raw["x"]) or not _finite_coordinate(raw["y"]):
        problems.append(f"virtual boundary node {expected_id!r} must have finite coordinates")
    if raw["params"] != {}:
        problems.append(f"virtual boundary node {expected_id!r} must have empty params")
    if raw["title"] != title:
        problems.append(f"virtual boundary node {expected_id!r} must have title {title!r}")
    if raw["muted"] is not False:
        problems.append(f"virtual boundary node {expected_id!r} must not be muted")
    return problems


def _validate_effect_data(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["effect fragment must be a JSON object"]
    if set(data) != _TOP_KEYS:
        missing = sorted(_TOP_KEYS - set(data))
        extra = sorted(set(data) - _TOP_KEYS)
        return [f"effect fragment keys must be exactly {sorted(_TOP_KEYS)}; missing={missing}, extra={extra}"]
    if data["format"] != EFFECT_FORMAT:
        return [f"effect format must be {EFFECT_FORMAT!r}"]
    version = data["version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != EFFECT_FORMAT_VERSION:
        return [f"effect version must be integer {EFFECT_FORMAT_VERSION}"]
    for key in ("name", "title", "description"):
        if not isinstance(data[key], str):
            return [f"effect {key} must be a string"]
    raw_nodes, raw_links = data["nodes"], data["links"]
    if not isinstance(raw_nodes, list):
        return ["effect nodes must be a list"]
    if not isinstance(raw_links, list):
        return ["effect links must be a list"]

    problems: list[str] = []
    kind_by_id: dict[str, str] = {}
    virtual_counts = {VIRTUAL_INPUT_ID: 0, VIRTUAL_OUTPUT_ID: 0}
    real_count = 0
    for raw in raw_nodes:
        if not isinstance(raw, dict) or set(raw) != _NODE_KEYS:
            problems.append(f"effect node keys must be exactly {sorted(_NODE_KEYS)}")
            continue
        node_id, kind = raw["id"], raw["kind"]
        if not isinstance(node_id, str) or not node_id:
            problems.append("effect node id must be a non-empty string")
            continue
        if not isinstance(kind, str):
            problems.append(f"effect node {node_id!r} kind must be a string")
            continue
        if node_id in kind_by_id:
            problems.append(f"duplicate node id {node_id!r}")
            continue
        if kind in _VIRTUAL_KINDS or node_id in _VIRTUAL_IDS:
            if kind == VIRTUAL_INPUT_KIND and node_id == VIRTUAL_INPUT_ID:
                problems.extend(_validate_virtual(raw, VIRTUAL_INPUT_ID, VIRTUAL_INPUT_KIND, "Input"))
                virtual_counts[VIRTUAL_INPUT_ID] += 1
            elif kind == VIRTUAL_OUTPUT_KIND and node_id == VIRTUAL_OUTPUT_ID:
                problems.extend(_validate_virtual(raw, VIRTUAL_OUTPUT_ID, VIRTUAL_OUTPUT_KIND, "Output"))
                virtual_counts[VIRTUAL_OUTPUT_ID] += 1
            else:
                problems.append(f"invalid virtual boundary node id/kind ({node_id!r}, {kind!r})")
            kind_by_id[node_id] = kind
            continue
        if kind not in NODE_KINDS:
            problems.append(f"unknown effect node kind {kind!r}")
            continue
        if kind in ("input", "viewer") or not NODE_KINDS[kind].removable:
            problems.append(f"protected node kind {kind!r} cannot appear in an effect")
            continue
        declared = {spec.name for spec in NODE_KINDS[kind].params}
        if not isinstance(raw["params"], dict):
            problems.append(f"params of node {node_id!r} must be an object")
            continue
        if set(raw["params"]) != declared:
            missing = sorted(declared - set(raw["params"]))
            extra = sorted(set(raw["params"]) - declared)
            problems.append(f"params of node {node_id!r} must be complete; missing={missing}, extra={extra}")
            continue
        try:
            _strict_node(raw, set())
        except (KeyError, TypeError, ValueError) as exc:
            problems.append(f"invalid node {node_id!r}: {exc}")
            continue
        kind_by_id[node_id] = kind
        real_count += 1

    if problems:
        return problems
    if virtual_counts[VIRTUAL_INPUT_ID] != 1:
        problems.append(f"effect must have exactly one virtual input, found {virtual_counts[VIRTUAL_INPUT_ID]}")
    if virtual_counts[VIRTUAL_OUTPUT_ID] != 1:
        problems.append(f"effect must have exactly one virtual output, found {virtual_counts[VIRTUAL_OUTPUT_ID]}")
    if real_count == 0:
        problems.append("effect must contain at least one real node")
    if problems:
        return problems

    links: list[Link] = []
    target_sockets: set[tuple[str, str]] = set()
    for raw in raw_links:
        if not isinstance(raw, dict) or set(raw) != _LINK_KEYS:
            problems.append(f"effect link keys must be exactly {sorted(_LINK_KEYS)}")
            continue
        source, target = raw["source"], raw["target"]
        source_socket, target_socket = raw["source_socket"], raw["target_socket"]
        if not all(isinstance(value, str) and value for value in (source, target, source_socket, target_socket)):
            problems.append("effect link source, target and sockets must be non-empty strings")
            continue
        if source not in kind_by_id or target not in kind_by_id:
            problems.append(f"effect link points at a missing node ({source!r} -> {target!r})")
            continue
        if source == target:
            problems.append(f"effect link cannot connect node {source!r} to itself")
            continue
        source_spec = _spec_for_kind(kind_by_id[source])
        target_spec = _spec_for_kind(kind_by_id[target])
        out_socket = source_spec.output(source_socket) if source_spec is not None else None
        in_socket = target_spec.input(target_socket) if target_spec is not None else None
        if out_socket is None or in_socket is None:
            problems.append(f"effect link uses an unknown socket ({source!r}:{source_socket!r} -> "
                            f"{target!r}:{target_socket!r})")
            continue
        if not sockets_compatible(out_socket.type, in_socket.type):
            problems.append(f"effect link has incompatible sockets ({source_socket!r} -> {target_socket!r})")
            continue
        if (target, target_socket) in target_sockets:
            problems.append(f"duplicate target socket {target!r}:{target_socket!r}")
            continue
        target_sockets.add((target, target_socket))
        if target == VIRTUAL_INPUT_ID:
            problems.append("virtual input cannot have incoming links")
        if source == VIRTUAL_OUTPUT_ID:
            problems.append("virtual output cannot have outgoing links")
        links.append(Link(source, target, source_socket, target_socket))
    if problems:
        return problems

    node_ids = set(kind_by_id)
    forward: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    reverse: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    indegree = {node_id: 0 for node_id in node_ids}
    for link in links:
        forward[link.source].append(link.target)
        reverse[link.target].append(link.source)
        indegree[link.target] += 1
    queue = [node_id for node_id in node_ids if indegree[node_id] == 0]
    visited = 0
    while queue:
        node_id = queue.pop()
        visited += 1
        for target in forward[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if visited != len(node_ids):
        problems.append("effect fragment contains a cycle")

    input_links = [link for link in links if link.source == VIRTUAL_INPUT_ID]
    output_links = [link for link in links if link.target == VIRTUAL_OUTPUT_ID]
    if len(input_links) != 1:
        problems.append(f"effect must have exactly one link leaving the virtual input, found {len(input_links)}")
    else:
        link = input_links[0]
        target_kind = kind_by_id[link.target]
        socket = _spec_for_kind(target_kind).input(link.target_socket)
        if link.target in _VIRTUAL_IDS or socket is None or socket.type is not SocketType.IMAGE:
            problems.append("effect input boundary must connect to an Image input of a real node")
    if len(output_links) != 1:
        problems.append(f"effect must have exactly one link entering the virtual output, found {len(output_links)}")
    else:
        link = output_links[0]
        source_kind = kind_by_id[link.source]
        socket = _spec_for_kind(source_kind).output(link.source_socket)
        if link.source in _VIRTUAL_IDS or socket is None or socket.type is not SocketType.IMAGE:
            problems.append("effect output boundary must come from an Image output of a real node")

    def _reach(start_ids: Iterable[str], graph: dict[str, list[str]]) -> set[str]:
        seen: set[str] = set(start_ids)
        stack = list(seen)
        while stack:
            current = stack.pop()
            for neighbour in graph[current]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    stack.append(neighbour)
        return seen

    can_reach_output = _reach([VIRTUAL_OUTPUT_ID], reverse)
    real_ids = [node_id for node_id in kind_by_id if node_id not in _VIRTUAL_IDS]
    generators = [node_id for node_id in real_ids if not NODE_KINDS[kind_by_id[node_id]].inputs]
    reachable = _reach([VIRTUAL_INPUT_ID, *generators], forward)
    for node_id in real_ids:
        if node_id not in can_reach_output:
            problems.append(f"disconnected node {node_id!r} does not reach the effect output")
        elif node_id not in reachable:
            problems.append(f"disconnected node {node_id!r} is not reachable from the effect input or a source")
    return problems


def extract_effect(graph, node_ids: Iterable[str], *, name: str, title: str | None = None,
                   description: str = "") -> EffectFragment:
    """Extract the selected real nodes (their induced subgraph) into a validated effect fragment."""
    ids = list(node_ids)
    if not ids:
        raise ValueError("select at least one real node to extract an effect")
    if len(set(ids)) != len(ids):
        raise ValueError("effect selection contains duplicate node ids")
    selected = set(ids)
    real_nodes = []
    for node_id in ids:
        node = graph.nodes.get(node_id)
        if node is None:
            raise ValueError(f"unknown node {node_id!r}")
        if node.kind in ("input", "viewer") or not node.removable:
            raise ValueError(f"the {node.title} node cannot be part of an effect")
        real_nodes.append(node)
    incoming = [link for link in graph.links if link.target in selected and link.source not in selected]
    outgoing = [link for link in graph.links if link.source in selected and link.target not in selected]
    if len(incoming) != 1:
        raise ValueError(f"effect selection needs exactly one incoming boundary link, found {len(incoming)}")
    if len(outgoing) != 1:
        raise ValueError(f"effect selection needs exactly one outgoing boundary link, found {len(outgoing)}")
    internal = [link for link in graph.links if link.source in selected and link.target in selected]
    min_x = min(node.x for node in real_nodes)
    min_y = min(node.y for node in real_nodes)
    translated: list[GraphNode] = []
    for node in real_nodes:
        x = float(node.x - min_x)
        y = float(node.y - min_y)
        translated.append(GraphNode(node.id, node.kind, 0.0 if abs(x) < 1e-12 else x,
                                    0.0 if abs(y) < 1e-12 else y, copy.deepcopy(node.params),
                                    node.title_override, bool(node.muted)))
    max_x = max((node.x for node in translated), default=0.0)
    virtual_input = GraphNode(VIRTUAL_INPUT_ID, VIRTUAL_INPUT_KIND, 0.0, 0.0, {}, "Input", False)
    virtual_output = GraphNode(VIRTUAL_OUTPUT_ID, VIRTUAL_OUTPUT_KIND, max_x + 180.0, 0.0, {}, "Output", False)
    links = [Link(VIRTUAL_INPUT_ID, incoming[0].target, "output", incoming[0].target_socket)]
    links.extend(Link(link.source, link.target, link.source_socket, link.target_socket) for link in internal)
    links.append(Link(outgoing[0].source, VIRTUAL_OUTPUT_ID, outgoing[0].source_socket, "input"))
    fragment = EffectFragment(
        name=name,
        title=name if title is None else title,
        description=description,
        nodes=[virtual_input, *translated, virtual_output],
        links=links,
    )
    problems = fragment.validate()
    if problems:
        raise ValueError("; ".join(problems))
    return fragment


def apply_effect_to_graph(graph, fragment: EffectFragment, link: Link) -> list[str]:
    """Splice a cloned fragment in place of `link`; returns the inserted node ids in fragment order."""
    if not isinstance(fragment, EffectFragment):
        raise ValueError("an EffectFragment is required")
    problems = fragment.validate()
    if problems:
        raise ValueError("; ".join(problems))
    if link not in graph.links:
        raise ValueError("that link no longer exists")
    source, target = graph.nodes.get(link.source), graph.nodes.get(link.target)
    if source is None or target is None:
        raise ValueError("that link points at a missing node")
    out_spec = graph.output_socket(link.source, link.source_socket)
    in_spec = graph.input_socket(link.target, link.target_socket)
    if out_spec is None:
        raise ValueError(f"the {source.title} node has no {link.source_socket!r} output")
    if in_spec is None:
        raise ValueError(f"the {target.title} node has no {link.target_socket!r} input")
    if out_spec.type is not SocketType.IMAGE or in_spec.type is not SocketType.IMAGE:
        raise ValueError("effects can only be applied to an Image link")

    real_nodes = [node for node in fragment.nodes if node.kind not in _VIRTUAL_KINDS]
    counter = graph._counter
    new_ids: dict[str, str] = {}
    ordered_ids: list[str] = []
    used = set(graph.nodes)
    for node in real_nodes:
        while True:
            counter += 1
            candidate = f"{node.kind}-{counter}"
            if candidate not in used:
                break
        used.add(candidate)
        new_ids[node.id] = candidate
        ordered_ids.append(candidate)

    origin_x = float(target.x) - 180.0
    origin_y = float(target.y)
    new_nodes: list[GraphNode] = []
    for node, node_id in zip(real_nodes, ordered_ids):
        x, y = origin_x + node.x, origin_y + node.y
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("effect node positions must be finite")
        new_nodes.append(GraphNode(node_id, node.kind, x, y, copy.deepcopy(node.params),
                                   node.title_override, bool(node.muted)))
    mapped: list[Link] = []
    for frag_link in fragment.links:
        if frag_link.source == VIRTUAL_INPUT_ID:
            mapped.append(Link(link.source, new_ids[frag_link.target], link.source_socket,
                               frag_link.target_socket))
        elif frag_link.target == VIRTUAL_OUTPUT_ID:
            mapped.append(Link(new_ids[frag_link.source], link.target, frag_link.source_socket,
                               link.target_socket))
        else:
            mapped.append(Link(new_ids[frag_link.source], new_ids[frag_link.target],
                               frag_link.source_socket, frag_link.target_socket))
    remaining = list(graph.links)
    remaining.remove(link)
    prospective = remaining + mapped
    target_sockets: set[tuple[str, str]] = set()
    for prospective_link in prospective:
        key = (prospective_link.target, prospective_link.target_socket)
        if key in target_sockets:
            raise ValueError(f"duplicate target socket {prospective_link.target!r}:{prospective_link.target_socket!r}")
        target_sockets.add(key)
    node_ids = set(graph.nodes) | set(ordered_ids)
    indegree = {node_id: 0 for node_id in node_ids}
    forward: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    for prospective_link in prospective:
        if prospective_link.source in node_ids and prospective_link.target in node_ids:
            forward[prospective_link.source].append(prospective_link.target)
            indegree[prospective_link.target] += 1
    queue = [node_id for node_id in node_ids if indegree[node_id] == 0]
    visited = 0
    while queue:
        node_id = queue.pop()
        visited += 1
        for target_id in forward[node_id]:
            indegree[target_id] -= 1
            if indegree[target_id] == 0:
                queue.append(target_id)
    if visited != len(node_ids):
        raise ValueError("applying that effect would create a cycle")

    graph._counter = counter
    for node in new_nodes:
        graph.nodes[node.id] = node
    graph.links = prospective
    return ordered_ids


def _load_builtin_directory(directory) -> tuple[EffectFragment, ...]:
    """Load every `*.fxe.json` in `directory` in sorted file-name order, failing loudly on corruption."""
    entries = sorted(
        ((entry.name, entry) for entry in directory.iterdir()
         if getattr(entry, "name", "").endswith(EFFECT_EXTENSION) and entry.is_file()),
        key=lambda item: item[0],
    )
    if not entries:
        raise ValueError(f"no effect files (*.fxe.json) found in {directory}")
    fragments: list[EffectFragment] = []
    for name, entry in entries:
        try:
            text = entry.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"Invalid effect file {name}: not valid UTF-8: {exc}") from exc
        if isinstance(text, bytes):
            try:
                text = text.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Invalid effect file {name}: not valid UTF-8: {exc}") from exc
        try:
            data = json.loads(text)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid effect JSON in {name}: {exc}") from exc
        try:
            fragment = EffectFragment.from_dict(data)
        except ValueError as exc:
            raise ValueError(f"Invalid effect fragment in {name}: {exc}") from exc
        problems = fragment.validate()
        if problems:
            raise ValueError(f"Invalid effect fragment in {name}: {'; '.join(problems)}")
        fragments.append(fragment)
    return tuple(fragments)


def builtin_effects() -> tuple[EffectFragment, ...]:
    """Fresh copies of every built-in effect shipped in package data, in sorted file-name order."""
    directory = importlib.resources.files("fractalchemy.compositor").joinpath("builtin_effects")
    return _load_builtin_directory(directory)


def load_effect_file(path: str | Path) -> EffectFragment:
    """Read and strictly validate one effect JSON file; IO errors propagate as OSError."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Invalid effect file {p}: not valid UTF-8: {exc}") from exc
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid effect JSON in {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Invalid effect file {p}: expected a JSON object")
    try:
        return EffectFragment.from_dict(data)
    except ValueError as exc:
        raise ValueError(f"Invalid effect file {p}: {exc}") from exc


def save_effect_file(path: str | Path, fragment: EffectFragment) -> None:
    """Validate `fragment` and write canonical UTF-8 JSON atomically to exactly `path`."""
    if not isinstance(fragment, EffectFragment):
        raise ValueError("an EffectFragment is required")
    problems = fragment.validate()
    if problems:
        raise ValueError("; ".join(problems))
    p = Path(path)
    payload = json.dumps(fragment.to_dict(), sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    fd, tmp_name = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, p)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def ensure_effect_extension(path: str | Path) -> Path:
    """Return `path` unchanged if its name ends with `.fxe.json`; otherwise append the extension."""
    p = Path(path)
    if p.name.endswith(EFFECT_EXTENSION):
        return p
    return p.with_name(p.name + EFFECT_EXTENSION)


__all__ = [
    "EFFECT_FORMAT",
    "EFFECT_FORMAT_VERSION",
    "EFFECT_EXTENSION",
    "VIRTUAL_INPUT_ID",
    "VIRTUAL_OUTPUT_ID",
    "VIRTUAL_INPUT_KIND",
    "VIRTUAL_OUTPUT_KIND",
    "EffectFragment",
    "extract_effect",
    "apply_effect_to_graph",
    "builtin_effects",
    "load_effect_file",
    "save_effect_file",
    "ensure_effect_extension",
]
