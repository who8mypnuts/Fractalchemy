"""The compositor's Save… dialog and the thin wrapper over the shared image writer.

The composite stays linear and straight-alpha until the write:

* **OpenEXR** keeps those scene-linear float values (`save_linear_image`) — HDR values and full float
  precision survive, with the scene-linear colourspace recorded in the attributes;
* **display-referred formats** (PNG / TIFF / JPEG …) are converted through the selected display
  transform (`to_display_uint16`) into the uint16 shape the renderer hands to `save_image`.

The grading recipe is embedded as plain text either way.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ...compositor.evaluate import to_display_uint16
from ...render.output import (DEPTH_LABELS, FORMATS, SaveOptions, format_for_path, output_format, save_image,
                              save_linear_image, with_extension)
from ...widgets.silent import blocked
from ..render_output_panel import fill_depth_combo, fill_format_combo, sync_format_controls


class CompositorSaveDialog(QDialog):
    """Choose the file, format and encoding for a saved composite."""

    def __init__(self, default_path: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Save composite")
        self._depth_explicit = False                       # the user picked a depth; stop overriding it for EXR
        self.path_edit = QLineEdit(default_path, self)
        self.browse = QPushButton("Browse…", self)
        self.format_box = QComboBox(self)
        self.depth = QComboBox(self)
        self.quality = QSpinBox(self)
        self.lossless = QCheckBox("Lossless", self)
        self.transparent = QCheckBox("Transparent background", self)
        self.embed = QCheckBox(self)                     # the recipe is always embedded; only used to grey controls
        self.embed.setChecked(True)
        self.embed.hide()
        self._build()
        self._apply_default(default_path)

    def _build(self) -> None:
        fill_format_combo(self.format_box)
        fill_depth_combo(self.depth, DEPTH_LABELS)
        self.quality.setRange(1, 100)
        self.quality.setValue(95)
        self.quality.setSuffix(" %")
        self.path_edit.setPlaceholderText("Where to save the composite")
        self.browse.clicked.connect(self._browse)
        self.format_box.currentIndexChanged.connect(self._on_format_changed)
        self.depth.currentIndexChanged.connect(self._on_depth_changed)
        self.quality.valueChanged.connect(self._refresh)
        for box in (self.lossless, self.transparent):
            box.toggled.connect(self._refresh)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.browse)
        form = QFormLayout()
        form.addRow("File", path_row)
        form.addRow("Format", self.format_box)
        form.addRow("Depth", self.depth)
        form.addRow("Encoding", self._encoding_row())
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.buttons)
        self._refresh()

    def _encoding_row(self) -> QWidget:
        widget = QWidget(self)
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        for item in (self.quality, self.lossless, self.transparent):
            row.addWidget(item)
        row.addStretch(1)
        return widget

    def _apply_default(self, path: str) -> None:
        fmt = format_for_path(path)
        self.path_edit.setText(path)
        if fmt is not None and fmt.available:
            self.format_box.setCurrentIndex(self.format_box.findData(fmt.key))
        self._refresh()

    def _browse(self) -> None:
        filters = ";;".join(f"{f.label} (*{' *'.join(f.extensions)})" for f in FORMATS if f.available)
        current = output_format(self.format_box.currentData())
        chosen, selected = QFileDialog.getSaveFileName(self, "Save composite", self.path_edit.text().strip() or str(Path.home()),
                                                       filters, f"{current.label} (*{' *'.join(current.extensions)})")
        if not chosen:
            return
        if format_for_path(chosen) is None:
            label = selected.split(" (")[0]
            picked = next((f for f in FORMATS if f.label == label), current)
            chosen = with_extension(chosen, picked)
        self.path_edit.setText(chosen)
        fmt = format_for_path(chosen)
        if fmt is not None and fmt.available:
            self.format_box.setCurrentIndex(self.format_box.findData(fmt.key))
        self._refresh()

    def _on_format_changed(self, _index: int) -> None:
        fmt = output_format(self.format_box.currentData())
        if self.path_edit.text().strip():
            self.path_edit.setText(with_extension(self.path_edit.text().strip(), fmt))
        self._refresh()

    def _on_depth_changed(self, _index: int) -> None:
        self._depth_explicit = True                          # a deliberate pick: stop overriding it for EXR
        self._refresh()

    def _refresh(self, *_args) -> None:
        fmt = output_format(self.format_box.currentData())
        sync_format_controls(fmt, self.depth, self.quality, self.lossless, self.transparent, self.embed)
        if fmt.float_channels and not self._depth_explicit:
            with blocked(self.depth):
                self.depth.setCurrentIndex(self.depth.findData(32))   # a new EXR save defaults to full float

    # --- results ----------------------------------------------------------------------------------------------
    def path(self) -> Path:
        """The chosen destination."""
        return Path(self.path_edit.text().strip())

    def selected_format(self):
        """The chosen `OutputFormat`."""
        return output_format(self.format_box.currentData())

    def options(self) -> SaveOptions:
        """The encoding options the controls describe."""
        return SaveOptions(depth=int(self.depth.currentData() or 8), transparent=self.transparent.isChecked(),
                           quality=self.quality.value(), lossless=self.lossless.isChecked())


def save_composite(composite, path: str | Path, fmt, options: SaveOptions, recipe_text: str,
                   display_transform: str = "srgb", *, graph_json: str = "") -> Path:
    """Write a linear straight-alpha composite through the shared writer; returns the file path.

    OpenEXR keeps the composite scene-linear (no uint16 quantisation, HDR values preserved); the
    display-referred formats are converted through `display_transform` first, exactly as before.
    """
    path = Path(path)
    options = replace(options, parameters=recipe_text, parameters_key="compositor", graph_json=graph_json,
                      attributes={**options.attributes, "fractalchemy:recipe": recipe_text})
    if fmt.key == "exr":
        save_linear_image(composite, path, fmt, options)
    else:
        save_image(to_display_uint16(composite, display_transform), path, fmt, options)
    return path


__all__ = ["CompositorSaveDialog", "save_composite"]
