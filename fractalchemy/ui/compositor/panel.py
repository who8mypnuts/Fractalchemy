"""The compositor's panels: the source facts (and the input node's file picker) and the node editor.

The input node's file picker lives in the facts panel — a path field and *Browse…* — because a real
line edit inside a painted, zoomable canvas would not follow the graph.  The node shows the same
path, and clicking its *Browse…* button reaches the same picker.

The properties panel edits the **selected** node: every parameter of its kind, including those the
node frame does not show (enums, colours, file paths, text).  Each edit is applied through the
document, so it lands in the undo history; `refresh` keeps the widgets in step with undo / redo
without rebuilding them while they have focus.
"""

from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSpinBox,
                               QVBoxLayout, QWidget)

from ...compositor.diagnostics import EvaluationDiagnostic, format_diagnostic
from ...compositor.graph import GraphNode
from ...compositor.images import LoadedImage
from ...compositor.nodes import NODE_KINDS, ParamSpec, parse_colour
from ...widgets.layouts import row
from ...widgets.silent import blocked
from ...widgets.theming import colored_html

SLIDER_PARAMS = {"float", "int"}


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
        self.diagnostics = QLabel(self)
        self._diagnostics: list[EvaluationDiagnostic] = []
        for label in (self.source_facts, self.composite_facts, self.problems, self.diagnostics):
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
        self.problems_group = QGroupBox("Validation", self)
        problems_layout = QVBoxLayout(self.problems_group)
        problems_layout.addWidget(self.problems)
        self.problems_group.hide()
        self.diagnostics_group = QGroupBox("Diagnostics", self)
        diagnostics_layout = QVBoxLayout(self.diagnostics_group)
        diagnostics_layout.addWidget(self.diagnostics)
        self.diagnostics_group.hide()
        layout = QVBoxLayout(self)
        layout.addWidget(source)
        layout.addWidget(composite)
        layout.addWidget(self.problems_group)
        layout.addWidget(self.diagnostics_group)
        layout.addStretch(1)

    # --- data -------------------------------------------------------------------------------------------------
    def set_path(self, path: str) -> None:
        """Show `path` without emitting `path_changed`."""
        with blocked(self.path_edit):
            self.path_edit.setText(path)

    def set_source(self, image: LoadedImage | None, error: str = "", path: str = "") -> None:
        """The facts read from the source file, or why it could not be read.

        `path` names the source in the facts themselves (the line edit can be long and scrolled
        away); an `error` replaces the whole block with the load failure.
        """
        if error:
            self.source_facts.setText(colored_html(error, "error"))
            return
        if image is None:
            self.source_facts.setText("No image loaded.")
            return
        lines = [f"<b>{escape(path)}</b>"] if path else []
        lines += [
            f"<b>{image.size_text}</b> · {len(image.channels)} channel{'s' if len(image.channels) != 1 else ''} "
            f"({', '.join(image.channels) or '—'})",
            f"Colour: {image.colorspace}",
            f"Alpha: {image.alpha_text}",
            f"Values: {'linear' if image.linear else 'display-referred (sRGB), linearised on load'}",
        ]
        if image.notes:
            lines.extend(f"<i>{note}</i>" for note in image.notes)
        self.source_facts.setText("<br>".join(lines))

    def set_composite(self, size_text: str, problem: str = "", viewers: int = 1, active: str = "",
                      frame: int | None = None) -> None:
        """What the active Output node currently shows.

        `active` names the Output being shown (always, so the facts identify it even with one
        viewer); `frame` is the current evaluation frame, shown when it is not None.
        """
        if problem:
            self.composite_facts.setText(colored_html(problem, "error"))
            return
        bits = []
        if viewers > 1:
            bits.append(f"{viewers} viewers")
        if active:
            bits.append(f"showing <b>{active}</b>")
        which = f" · {' · '.join(bits)}" if bits else ""
        frame_text = "" if frame is None else f" · Frame <b>{frame}</b>"
        self.composite_facts.setText(f"<b>{size_text}</b> · linear, straight alpha, float32{which}{frame_text}<br>"
                                      "Displayed through the sRGB display curve. Saved as scene-linear float "
                                      "OpenEXR; display-referred 16-bit for LDR formats (PNG / TIFF / JPEG …).")

    def set_problems(self, problems: list[str]) -> None:
        """Graph validation remarks in their own group (hidden when there are none)."""
        if problems:
            self.problems.setText("<br>".join(colored_html(escape(problem), "warning") for problem in problems))
            self.problems_group.show()
        else:
            self.problems.setText("")
            self.problems_group.hide()

    def set_diagnostics(self, diagnostics: list[EvaluationDiagnostic]) -> None:
        """Evaluation diagnostics in their own group, separate from graph validation problems."""
        self._diagnostics = list(diagnostics or [])
        if not self._diagnostics:
            self.diagnostics.setText("")
            self.diagnostics_group.hide()
            return
        lines = []
        for item in self._diagnostics:
            if isinstance(item, str):
                role, text = "info", item
            else:
                role = item.severity if item.severity in ("error", "warning", "info") else "info"
                text = format_diagnostic(item)
            lines.append(colored_html(escape(text).replace("\n", "<br>"), role))
        self.diagnostics.setText("<br>".join(lines))
        self.diagnostics_group.show()

    # --- slots ------------------------------------------------------------------------------------------------
    def _on_path_committed(self) -> None:
        self.path_changed.emit(self.path_edit.text().strip())


class PropertiesPanel(QScrollArea):
    """Every parameter of the selected node, including the ones the frame cannot show.

    Signals:
        changed(str, str, object): Node id, parameter name and the new value.
        browse_requested(str, str): A `file` parameter wants a picker (node id, parameter name).
    """
    changed = Signal(str, str, object)
    browse_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self._node_id: str | None = None
        self._kind: str | None = None
        self._editors: dict[str, QWidget] = {}
        self._refreshers: dict[str, Callable[[str], None]] = {}
        self._diagnostics: list[EvaluationDiagnostic] = []
        self._building = False
        self.title = QLabel(self)
        self.title.setWordWrap(True)
        self.subtitle = QLabel(self)
        self.subtitle.setWordWrap(True)
        self.diagnostic_label = QLabel(self)
        self.diagnostic_label.setWordWrap(True)
        self.diagnostic_label.setTextFormat(Qt.TextFormat.RichText)
        self.diagnostic_label.hide()
        self.empty = QLabel("Select a node to edit its parameters.", self)
        self.empty.setWordWrap(True)
        self.form_host = QWidget(self)
        self.form = QFormLayout(self.form_host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addWidget(self.diagnostic_label)
        layout.addWidget(self.empty)
        layout.addWidget(self.form_host)
        layout.addStretch(1)
        self.setWidget(body)
        self._show_empty("Select a node to edit its parameters.")

    # --- data -------------------------------------------------------------------------------------------------
    @property
    def node_id(self) -> str | None:
        """The node being edited, if any."""
        return self._node_id

    def set_diagnostics(self, diagnostics: list[EvaluationDiagnostic]) -> None:
        """Show the evaluation diagnostics belonging to the currently selected node."""
        self._diagnostics = list(diagnostics or [])
        self._refresh_diagnostics()

    def diagnostics_text(self) -> str:
        """Plain text of the selected node's current diagnostics (empty when it has none)."""
        return "\n".join(format_diagnostic(item) for item in self._selected_diagnostics())

    def _selected_diagnostics(self) -> list[EvaluationDiagnostic]:
        if self._node_id is None:
            return []
        return [item for item in self._diagnostics
                if not isinstance(item, str) and item.node_id == self._node_id]

    def _refresh_diagnostics(self) -> None:
        items = self._selected_diagnostics()
        if not items:
            self.diagnostic_label.setText("")
            self.diagnostic_label.hide()
            return
        lines = []
        for item in items:
            role = item.severity if item.severity in ("error", "warning", "info") else "info"
            lines.append(colored_html(escape(format_diagnostic(item)).replace("\n", "<br>"), role))
        self.diagnostic_label.setText("<br>".join(lines))
        self.diagnostic_label.show()

    def set_node(self, node: GraphNode | None) -> None:
        """Rebuild the editors for `node` (or show the placeholder when None)."""
        if node is not None and node.id == self._node_id and node.kind == self._kind:
            self.refresh(node)
            return
        self._clear()
        self._node_id = node.id if node is not None else None
        self._kind = node.kind if node is not None else None
        if node is None:
            self._show_empty("Select a node to edit its parameters.")
            self._refresh_diagnostics()
            return
        spec = NODE_KINDS.get(node.kind, NODE_KINDS["exposure"])
        self.title.setText(f"<b>{node.title}</b>")
        self.subtitle.setText(colored_html(spec.description or spec.category, "dim_text"))
        if not spec.params:
            self._show_empty("This node has no parameters.")
            self._refresh_diagnostics()
            return
        self.empty.hide()
        self.form_host.show()
        self._building = True
        try:
            for param in spec.params:
                editor = self._make_editor(node, param)
                self._editors[param.name] = editor
                self.form.addRow(param.label, editor)
        finally:
            self._building = False
        self._refresh_diagnostics()

    def refresh(self, node: GraphNode | None) -> None:
        """Pull the graph's current values into the editors (no signals, focus-safe)."""
        if node is None or node.id != self._node_id:
            self.set_node(node)
            return
        for param in NODE_KINDS.get(node.kind, NODE_KINDS["exposure"]).params:
            editor = self._editors.get(param.name)
            if editor is None:
                continue
            self._set_editor_value(editor, param, node.params.get(param.name, param.default))
        self._refresh_diagnostics()

    def _set_editor_value(self, editor: QWidget, param: ParamSpec, value) -> None:
        if editor.hasFocus() or (isinstance(editor, QWidget) and editor.focusWidget() is not None):
            return
        self._building = True
        try:
            if isinstance(editor, QDoubleSpinBox):
                editor.setValue(float(value))
            elif isinstance(editor, QSpinBox):
                editor.setValue(int(value))
            elif isinstance(editor, QCheckBox):
                editor.setChecked(bool(value))
            elif isinstance(editor, QComboBox):
                index = editor.findText(str(value))
                if index >= 0:
                    editor.setCurrentIndex(index)
            elif isinstance(editor, QLineEdit):
                if editor.text() != str(value):
                    editor.setText(str(value))
            else:
                line = editor.findChild(QLineEdit)          # a file / colour host wraps its editor
                if line is not None and not line.hasFocus() and line.text() != str(value):
                    line.setText(str(value))
            refresher = self._refreshers.get(param.name)
            if refresher is not None:
                refresher(str(value))
        finally:
            self._building = False

    # --- construction -----------------------------------------------------------------------------------------
    def _clear(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self._editors.clear()
        self._refreshers.clear()

    def _show_empty(self, text: str) -> None:
        self.title.setText("")
        self.subtitle.setText("")
        self.form_host.hide()
        self.empty.setText(text)
        self.empty.show()

    def _make_editor(self, node: GraphNode, param: ParamSpec) -> QWidget:
        value = node.params.get(param.name, param.default)
        if param.kind == "bool":
            editor = QCheckBox(self.form_host)
            editor.setChecked(bool(value))
            editor.toggled.connect(lambda checked, p=param: self._emit(p, bool(checked)))
            return editor
        if param.kind == "enum":
            editor = QComboBox(self.form_host)
            editor.addItems(list(param.choices))
            if str(value) in param.choices:
                editor.setCurrentText(str(value))
            editor.currentTextChanged.connect(lambda text, p=param: self._emit(p, str(text)))
            return editor
        if param.kind == "int":
            editor = QSpinBox(self.form_host)
            editor.setRange(int(param.minimum), int(param.maximum))
            editor.setSingleStep(max(1, int(param.step)))
            editor.setValue(int(value))
            editor.setSuffix(param.suffix)
            editor.editingFinished.connect(lambda e=editor, p=param: self._emit(p, e.value()))
            return editor
        if param.kind == "float":
            editor = QDoubleSpinBox(self.form_host)
            editor.setRange(float(param.minimum), float(param.maximum))
            editor.setDecimals(3)
            editor.setSingleStep(max(1e-4, float(param.step)))
            editor.setValue(float(value))
            editor.setSuffix(param.suffix)
            editor.editingFinished.connect(lambda e=editor, p=param: self._emit(p, e.value()))
            return editor
        if param.kind == "color":
            return self._make_colour_editor(param, str(value))
        editor = QLineEdit(self.form_host)
        editor.setText(str(value))
        editor.editingFinished.connect(lambda e=editor, p=param: self._emit(p, e.text()))
        if param.kind == "file":
            host = QWidget(self.form_host)
            layout = QHBoxLayout(host)
            layout.setContentsMargins(0, 0, 0, 0)
            button = QPushButton("…", host)
            button.setFixedWidth(28)
            button.clicked.connect(lambda _checked=False, p=param: self.browse_requested.emit(self._node_id or "", p.name))
            layout.addWidget(editor, 1)
            layout.addWidget(button)
            host.setFocusProxy(editor)
            return host
        return editor

    def _make_colour_editor(self, param: ParamSpec, value: str) -> QWidget:
        host = QWidget(self.form_host)
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        editor = QLineEdit(value, host)
        swatch = QPushButton(host)
        swatch.setFixedWidth(28)
        committed = [value]

        def paint_swatch(text: str) -> None:
            swatch.setStyleSheet(f"QPushButton {{ background: {text}; border: 1px solid #00000055; }}")

        def commit(text: str) -> None:
            hex_text = parse_colour(text, "")
            if not hex_text:                                # unparsable: keep the last good colour
                with blocked(editor):
                    editor.setText(committed[0])
                paint_swatch(committed[0])
                return
            committed[0] = hex_text
            paint_swatch(hex_text)
            if editor.text() != hex_text:
                with blocked(editor):
                    editor.setText(hex_text)
            self._emit(param, hex_text)

        def pick() -> None:
            colour = QColorDialog.getColor(parent=self, title=f"{param.label}")
            if colour.isValid():
                commit(colour.name())

        def show(text: str) -> None:
            text = text if text.startswith("#") else "#000000"
            committed[0] = text
            paint_swatch(text)

        self._refreshers[param.name] = show
        show(value)
        editor.editingFinished.connect(lambda e=editor: commit(e.text()))
        swatch.clicked.connect(pick)
        layout.addWidget(editor, 1)
        layout.addWidget(swatch)
        return host

    # --- emitting ---------------------------------------------------------------------------------------------
    def _emit(self, param: ParamSpec, value) -> None:
        if self._building or self._node_id is None:
            return
        self.changed.emit(self._node_id, param.name, param.clamp(value))


__all__ = ["FactsPanel", "PropertiesPanel", "SLIDER_PARAMS"]
