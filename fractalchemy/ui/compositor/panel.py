"""The compositor's facts panel: the source path and what was read, and what the composite is.

The input node's file picker lives here — a path field and *Browse…* — because a real line edit
inside a painted, zoomable canvas would not follow the graph.  The node shows the same path, and
clicking its *Browse…* button reaches the same picker.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGroupBox, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ...compositor.images import LoadedImage
from ...widgets.layouts import row
from ...widgets.silent import blocked
from ...widgets.theming import colored_html


class FactsPanel(QWidget):
    """The source and composite facts, and the input node's file picker.

    Signals:
        browse_requested(): *Browse…* was clicked.
        path_changed(str): The path field was committed (Enter / focus out).
    """
    browse_requested = Signal()
    path_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.path_edit = QLineEdit(self)
        self.browse = QPushButton("Browse…", self)
        self.source_facts = QLabel(self)
        self.composite_facts = QLabel(self)
        self.problems = QLabel(self)
        for label in (self.source_facts, self.composite_facts, self.problems):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.RichText)
        self._build()
        self.path_edit.editingFinished.connect(self._on_path_committed)
        self.browse.clicked.connect(self.browse_requested)

    def _build(self) -> None:
        self.path_edit.setPlaceholderText("An image file — PNG, TIFF, JPEG, EXR …")
        source = QGroupBox("Source", self)
        source_layout = QVBoxLayout(source)
        source_layout.addLayout(row(self.path_edit, self.browse, stretch_first=True))
        source_layout.addWidget(self.source_facts)
        composite = QGroupBox("Composite", self)
        composite_layout = QVBoxLayout(composite)
        composite_layout.addWidget(self.composite_facts)
        layout = QVBoxLayout(self)
        layout.addWidget(source)
        layout.addWidget(composite)
        layout.addWidget(self.problems)
        layout.addStretch(1)

    # --- data -------------------------------------------------------------------------------------------------
    def set_path(self, path: str) -> None:
        """Show `path` without emitting `path_changed`."""
        with blocked(self.path_edit):
            self.path_edit.setText(path)

    def set_source(self, image: LoadedImage | None, error: str = "") -> None:
        """The facts read from the source file, or why it could not be read."""
        if error:
            self.source_facts.setText(colored_html(error, "error"))
            return
        if image is None:
            self.source_facts.setText("No image loaded.")
            return
        lines = [
            f"<b>{image.size_text}</b> · {len(image.channels)} channel{'s' if len(image.channels) != 1 else ''} "
            f"({', '.join(image.channels) or '—'})",
            f"Colour: {image.colorspace}",
            f"Alpha: {image.alpha_text}",
            f"Values: {'linear' if image.linear else 'display-referred (sRGB), linearised on load'}",
        ]
        if image.notes:
            lines.extend(f"<i>{note}</i>" for note in image.notes)
        self.source_facts.setText("<br>".join(lines))

    def set_composite(self, size_text: str, problem: str = "") -> None:
        """What the Output node currently shows."""
        if problem:
            self.composite_facts.setText(colored_html(problem, "error"))
            return
        self.composite_facts.setText(f"<b>{size_text}</b> · linear, straight alpha, float32<br>"
                                     "Displayed through the sRGB curve; saved as display-referred 16-bit.")

    def set_problems(self, problems: list[str]) -> None:
        """Graph validation remarks (hidden when there are none)."""
        self.problems.setText(colored_html("; ".join(problems), "warning") if problems else "")
        self.problems.setVisible(bool(problems))

    # --- slots ------------------------------------------------------------------------------------------------
    def _on_path_committed(self) -> None:
        self.path_changed.emit(self.path_edit.text().strip())


__all__ = ["FactsPanel"]
