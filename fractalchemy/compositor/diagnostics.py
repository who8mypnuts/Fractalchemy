"""Structured evaluation diagnostics — the single Qt-free diagnostic model used by the compositor.

Graph *validation* produces plain structural strings in ``CompositorGraph.validate()``.  *Evaluation*
diagnostics are separate, richer records: every entry names the node (or leaves ``node_id`` empty for
graph-level messages), carries machine-readable ``kind`` / ``severity`` fields and preserves the
underlying exception detail for strict failures.

``EvaluationDiagnostic`` and ``EvaluationError`` live here only; every other module imports them from
this module so later work extends one type rather than introducing competing models.
"""

from __future__ import annotations

from dataclasses import dataclass

SEVERITIES = frozenset({"info", "warning", "error"})


@dataclass(frozen=True)
class EvaluationDiagnostic:
    """One structured evaluation record (a warning, information note or fatal node failure).

    Attributes:
        severity: ``"info"``, ``"warning"`` or ``"error"``.  Fatal failures always use ``"error"``.
        node_id: The failing / related node id, or ``""`` for a graph-level entry.
        kind: Stable machine token such as ``"processor"``, ``"shape"``, ``"domain"`` or ``"muted"``.
        title: Human-readable title (the node's display title, or a graph-level title).
        message: The one-line diagnostic message.
        detail: Optional supporting detail, usually the original exception type and text.
        fatal: Whether the error stops strict evaluation.  Fatal errors imply ``severity == "error"``.
    """
    severity: str
    node_id: str
    kind: str
    title: str
    message: str
    detail: str = ""
    fatal: bool = False

    def __post_init__(self) -> None:
        """Reject unknown severities and fatal records that do not use severity ``"error"``."""
        if self.severity not in SEVERITIES:
            raise ValueError(f"invalid diagnostic severity {self.severity!r}; expected one of {sorted(SEVERITIES)}")
        if self.fatal and self.severity != "error":
            raise ValueError("a fatal diagnostic must have severity 'error'")

    def formatted(self, *, include_detail: bool = True) -> str:
        """This record as plain display text (title, node id, message and optional detail)."""
        where = f" ({self.node_id})" if self.node_id else ""
        text = f"{self.severity}: {self.title}{where}: {self.message}"
        if include_detail and self.detail and self.detail not in text:
            text += f"\n{self.detail}"
        return text

    def __str__(self) -> str:
        """Alias for :meth:`formatted` (severity, title, node id, message and detail)."""
        return self.formatted()


def format_diagnostic(diagnostic: EvaluationDiagnostic, *, include_detail: bool = True) -> str:
    """Plain-text rendering of one diagnostic (used by errors and UI labels)."""
    return diagnostic.formatted(include_detail=include_detail)


class EvaluationError(Exception):
    """A strict evaluation failure carrying the structured ``EvaluationDiagnostic`` that caused it."""

    def __init__(self, diagnostic: EvaluationDiagnostic):
        """Store the structured diagnostic that caused this strict evaluation failure."""
        self.diagnostic = diagnostic
        super().__init__(format_diagnostic(diagnostic))


class EvaluationCancelled(Exception):
    """Signal that an evaluation job was aborted by its cancellation callable.

    The job API catches this exception at its boundary and returns a cancelled result instead of
    propagating it; no diagnostic is recorded for a cancellation.
    """


__all__ = ["EvaluationDiagnostic", "EvaluationError", "EvaluationCancelled", "SEVERITIES", "format_diagnostic"]
