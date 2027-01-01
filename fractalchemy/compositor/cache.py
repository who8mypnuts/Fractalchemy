"""Bounded in-memory compositor evaluation cache and canonical node fingerprints.

The cache is Qt-free, owns no module-global state and stores per-node output dictionaries keyed by
:func:`fingerprint_node` digests.  Arrays are deep-copied on both ``put`` and ``get`` so callers never
share mutable buffers with the cache.  Accounting counts only the ``nbytes`` of stored :class:`Value`
arrays, and eviction is least-recently-used within an exact byte budget.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from .nodes import Value

#: Bumped whenever processor or fingerprint semantics change in a way that invalidates cached outputs.
EVALUATION_VERSION = 1


@dataclass(frozen=True)
class CacheStats:
    """A snapshot of a cache's entry count, stored bytes and configured byte budget."""
    entries: int
    bytes: int
    limit_bytes: int


def _copy_value(value: Value) -> Value:
    """An independent copy of one typed value."""
    return Value(value.type, np.array(value.array, copy=True))


def _copy_outputs(outputs: Mapping[str, Value]) -> dict[str, Value]:
    """An independent copy of a node's output dictionary."""
    return {key: _copy_value(value) for key, value in outputs.items()}


class NodeCache:
    """A bounded LRU cache of per-node output dictionaries, keyed by node fingerprint."""

    def __init__(self, limit_bytes: int):
        """
        Args:
            limit_bytes: Maximum total ``array.nbytes`` of stored outputs; must be ``>= 0``.
        """
        if limit_bytes < 0:
            raise ValueError(f"cache limit_bytes must be >= 0, got {limit_bytes!r}")
        self.limit_bytes = int(limit_bytes)
        self._entries: OrderedDict[str, tuple[dict[str, Value], int]] = OrderedDict()
        self._bytes = 0

    def get(self, key: str) -> dict[str, Value] | None:
        """A fresh deep copy of the outputs stored under `key`, or ``None`` on a miss."""
        entry = self._entries.get(key)
        if entry is None:
            return None
        self._entries.move_to_end(key)
        return _copy_outputs(entry[0])

    def put(self, key: str, outputs: Mapping[str, Value]) -> None:
        """Store a deep copy of `outputs` under `key`, evicting least-recently-used entries as needed."""
        copied = _copy_outputs(outputs)
        size = sum(value.array.nbytes for value in copied.values())
        if self.limit_bytes == 0 or size > self.limit_bytes:
            return
        if key in self._entries:
            _, old_size = self._entries.pop(key)
            self._bytes -= old_size
        while self._entries and self._bytes + size > self.limit_bytes:
            _, (_, old_size) = self._entries.popitem(last=False)
            self._bytes -= old_size
        self._entries[key] = (copied, size)
        self._bytes += size

    def discard(self, key: str) -> bool:
        """Drop one stored entry; returns whether it was present."""
        entry = self._entries.pop(key, None)
        if entry is None:
            return False
        self._bytes -= entry[1]
        return True

    def clear(self) -> None:
        """Drop every stored entry and reset the byte count to zero."""
        self._entries.clear()
        self._bytes = 0

    def stats(self) -> CacheStats:
        """Current entry count, stored bytes and configured byte budget."""
        return CacheStats(len(self._entries), self._bytes, self.limit_bytes)


def _canonical_json(value: Any) -> str:
    """Deterministic compact JSON with sorted keys and ASCII escaping; repr for other objects."""
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=repr)
    except (TypeError, ValueError):
        return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str,
                          skipkeys=True)


def fingerprint_node(node, input_fingerprints: Mapping[str, str], *, source_token: object,
                     source_shape: tuple[int, int], frame: int, domain: tuple[int, int] | None,
                     version: int = EVALUATION_VERSION) -> str:
    """A stable SHA-256 digest of everything that determines a node's output.

    The digest covers the node kind and canonical params, every declared input socket in declaration
    order paired with its upstream fingerprint (a distinct ``null`` sentinel when absent), the source
    identity token and shape, frame, resolved domain, muted flag and evaluation version.  Node ids,
    unrelated routing metadata and graph neighbours that do not feed a declared input are excluded.
    """
    inputs = [[spec.key, input_fingerprints.get(spec.key)] for spec in node.inputs]
    payload = {
        "kind": node.kind,
        "params": node.params,
        "inputs": inputs,
        "source_token": source_token,
        "source_shape": list(source_shape),
        "frame": int(frame),
        "domain": None if domain is None else list(domain),
        "muted": bool(getattr(node, "muted", False)),
        "version": int(version),
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


__all__ = ["EVALUATION_VERSION", "CacheStats", "NodeCache", "fingerprint_node"]
