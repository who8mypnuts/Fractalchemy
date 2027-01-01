"""The compositor canvas: a painted node graph (grid, wires, draggable nodes, sliders, pan and zoom).

A plain painted `QWidget` with explicit mouse handling and the pure-Python graph behind it — the
same idiom as `widgets/timeline.py`.  It never owns the graph: it calls the `CompositorDocument`,
which records gesture-level undo, and reports what the window needs through signals.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QMimeData, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QImage, QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QWidget

from ...compositor.clipboard import MIME_TYPE, TEXT_PREFIX, parse_selection_payload, selection_payload, \
    serialize_payload
from ...compositor.document import CompositorDocument
from ...compositor.effects import builtin_effects
from ...compositor.graph import GraphNode, Link, sockets_compatible
from ...compositor.nodes import NODE_KINDS, ParamSpec
from ...widgets.theming import theme_color
from . import nodes as cells

MIN_SCALE, MAX_SCALE = 0.3, 2.5
GRID = 40.0
GRID_MAJOR = 200.0
SOCKET_HIT = 9.0
LINK_HIT = 6.0
ZOOM_STEP = 1.25
FINE_SLIDER = 0.1                                         # Ctrl makes a slider move ten times less per pixel


@dataclass
class _ParamDrag:
    """One slider drag: `anchor` is where the value last started from, so Ctrl can slow it down."""

    node_id: str
    spec: ParamSpec
    track: QRectF
    anchor_x: float
    anchor_fraction: float
    fine: bool = False


class _ParamEditor(QLineEdit):
    """The inline field over a parameter's number (Enter / focus-out commit through `editingFinished`)."""

    cancelled = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class GraphCanvas(QWidget):
    """The painted graph (see the module docstring).

    Signals:
        selection_changed(object): The primary selected node id (the last of `selected_ids`), or None.
        add_requested(QPointF): The graph-space point where a node should be added (double-click,
            empty-canvas context menu; the window shows the searchable Add popup there).
        browse_requested(): The input node's Browse button was clicked.
        status(str): A one-line remark for the status bar.
        effect_requested(object): A built-in effect chosen from the context menu.
        import_effect_requested(): Import Effect… chosen from the context menu.
        save_selection_effect_requested(): Save Selection as Effect… chosen from the context menu.
    """
    selection_changed = Signal(object)
    add_requested = Signal(QPointF)
    browse_requested = Signal()
    status = Signal(str)
    effect_requested = Signal(object)
    import_effect_requested = Signal()
    save_selection_effect_requested = Signal()

    def __init__(self, document: CompositorDocument, parent: QWidget | None = None):
        super().__init__(parent)
        self.document = document
        self._scale = 1.0
        self._offset = QPointF(40.0, 40.0)
        self._path = ""
        self._viewer_image: QImage | None = None
        self._viewer_images: dict[str, QImage] = {}
        self._collapsed: set[str] = set()
        self._selected_ids: list[str] = []            # selected node ids, oldest first, primary always last
        self._selected_link: Link | None = None
        self._drag_node: str | None = None
        self._drag_origin: dict[str, tuple[float, float]] = {}
        self._drag_start_world = QPointF()
        self._node_drag_start = QPointF()
        self._drag_moved = False
        self._hover_link: Link | None = None
        self._drag_param: _ParamDrag | None = None
        self._param_editor: _ParamEditor | None = None
        self._link_drag: tuple[str, str] | None = None
        self._link_cursor = QPointF()
        self._link_gesture = False
        self._right_press: QPointF | None = None
        self._paste_count = 0                              # paste offsets step 32 px per paste, reset on copy
        self._cutting = False
        self._cut_start = QPointF()
        self._cut_current = QPointF()
        self._panning = False
        self._pan_start = QPointF()
        self._offset_start = QPointF()
        self.setMinimumSize(420, 320)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        document.add_listener(self._on_document_changed)

    # --- data -------------------------------------------------------------------------------------------------
    def set_path(self, path: str) -> None:
        """Show this source path in the input node."""
        self._path = path
        self.update()

    def set_viewer_image(self, image: QImage | None, viewer_id: str | None = None) -> None:
        """Show `image` in one Output node (None clears it); the primary viewer when `viewer_id` is None."""
        if viewer_id is None:
            viewer = self.document.graph.viewer_node()
            if viewer is None:
                return
            viewer_id = viewer.id
        if image is None:
            self._viewer_images.pop(viewer_id, None)
        else:
            self._viewer_images[viewer_id] = image
        primary = self.document.graph.viewer_node()
        self._viewer_image = self._viewer_images.get(primary.id) if primary is not None else None
        self.update()

    def viewer_image(self, viewer_id: str) -> QImage | None:
        """The composite currently painted in one Output node."""
        return self._viewer_images.get(viewer_id)

    def clear_viewer_images(self) -> None:
        """Forget every painted composite (a new source is about to be read)."""
        self._viewer_images.clear()
        self._viewer_image = None
        self.update()

    def is_collapsed(self, node_id: str) -> bool:
        """Whether this node is drawn as a title bar with its sockets only."""
        return node_id in self._collapsed

    def set_collapsed(self, node_id: str, collapsed: bool) -> bool:
        """Collapse or expand one node; returns whether the state changed."""
        if collapsed == self.is_collapsed(node_id):
            return False
        if collapsed:
            self._collapsed.add(node_id)
        else:
            self._collapsed.discard(node_id)
        self.update()
        return True

    def toggle_collapsed(self, node_id: str) -> bool:
        """Reverse one node's collapsed state; returns its new state."""
        collapsed = not self.is_collapsed(node_id)
        self.set_collapsed(node_id, collapsed)
        return collapsed

    def collapsed_nodes(self) -> set[str]:
        """The ids currently drawn collapsed (a copy)."""
        return set(self._collapsed)

    def clear_collapsed(self) -> None:
        """Expand every node (the graph itself is about to be replaced)."""
        if self._collapsed:
            self._collapsed.clear()
            self.update()

    def prune_viewer_images(self, keep: set[str]) -> None:
        """Drop cached composites of Output nodes that no longer exist."""
        stale = [key for key in self._viewer_images if key not in keep]
        if not stale:
            return
        for key in stale:
            self._viewer_images.pop(key, None)
        primary = self.document.graph.viewer_node()
        self._viewer_image = self._viewer_images.get(primary.id) if primary is not None else None
        self.update()

    @property
    def selected(self) -> str | None:
        """The primary selected node id (the last of `selected_ids`), if any."""
        return self._selected_ids[-1] if self._selected_ids else None

    @property
    def selected_link(self) -> Link | None:
        """The selected wire, if any."""
        return self._selected_link

    def selected_ids(self) -> list[str]:
        """The selected node ids, ordered oldest → newest with the primary always last (a copy)."""
        return list(self._selected_ids)

    def selected_nodes(self) -> list[GraphNode]:
        """The selected nodes in `selected_ids` order."""
        nodes = self.document.graph.nodes
        return [nodes[node_id] for node_id in self._selected_ids if node_id in nodes]

    def select_link(self, link: Link) -> bool:
        """Select `link` (clearing node selection); False when it is not in the graph."""
        if link not in self.document.graph.links:
            return False
        changed = self._selected_link != link or bool(self._selected_ids)
        self._selected_ids = []
        self._selected_link = link
        if changed:
            self.selection_changed.emit(None)
            self.update()
        return True

    def select(self, node_id: str | None) -> None:
        """Select a single node (None clears the selection and the selected link)."""
        self._set_selected([] if node_id is None else [node_id])

    def set_selection(self, node_ids, primary: str | None = None) -> None:
        """Select `node_ids` (deduplicated, order preserved) with `primary` moved to the end.

        Raises:
            ValueError: For an unknown node id, or a provided primary that is not in `node_ids`.
        """
        ids: list[str] = []
        for node_id in node_ids:
            if node_id not in self.document.graph.nodes:
                raise ValueError(f"unknown node {node_id!r}")
            if node_id not in ids:
                ids.append(node_id)
        if primary is not None:
            if primary not in ids:
                raise ValueError(f"the primary node {primary!r} is not in the selection")
            ids = [node_id for node_id in ids if node_id != primary] + [primary]
        self._set_selected(ids)

    def _set_selected(self, ids: list[str]) -> None:
        """Replace the selection with `ids` (primary last), clearing any selected link; emit once when changed."""
        old, had_link = self._selected_ids, self._selected_link is not None
        self._selected_ids = list(ids)
        self._selected_link = None
        if ids != old or had_link:
            self.selection_changed.emit(ids[-1] if ids else None)
            self.update()

    def _prune_selection(self) -> None:
        """Drop selected ids the graph no longer has, keeping the surviving order; emit once when changed."""
        nodes = self.document.graph.nodes
        survivors = [node_id for node_id in self._selected_ids if node_id in nodes]
        if survivors != self._selected_ids:
            self._selected_ids = survivors
            self.selection_changed.emit(survivors[-1] if survivors else None)

    def _on_document_changed(self) -> None:
        """Prune the selection to surviving nodes, then repaint (the graph changed)."""
        self._prune_selection()
        self.update()

    def clear_selection(self) -> None:
        """Clear both the selected node and the selected link (after the graph is replaced)."""
        had_selection = bool(self._selected_ids) or self._selected_link is not None
        self._selected_ids = []
        self._selected_link = None
        if had_selection:
            self.selection_changed.emit(None)
        self.update()

    def view_center_world(self) -> QPointF:
        """The graph point at the middle of the visible canvas."""
        return self.screen_to_world(QPointF(self.width() / 2, self.height() / 2))

    def add_node(self, kind: str) -> GraphNode | None:
        """Add a node near the middle of the view and select it."""
        centre = self.view_center_world()
        offset = 24.0 * (len(self.document.graph.nodes) % 5)
        node = self.document.add_node(kind, centre.x() - 150 + offset, centre.y() - 60 + offset)
        if node is not None:
            self.select(node.id)
        return node

    def add_node_at(self, kind: str, world: QPointF) -> GraphNode | None:
        """Add a node centred on `world`; when that point is on a wire, splice it into the wire instead."""
        width, height = cells.kind_size(kind)
        x, y = world.x() - width / 2, world.y() - height / 2
        if self._node_at(world) is None:
            link = self._link_at(world)
            if link is not None:
                node = self.document.insert_on_link(link, kind, x, y)
                if node is not None:
                    self.select(node.id)
                    return node
                self.status.emit(f"{NODE_KINDS.get(kind, NODE_KINDS['exposure']).title} "
                                 "cannot be spliced into a wire; added beside it")
        node = self.document.add_node(kind, x, y)
        if node is not None:
            self.select(node.id)
        return node

    def delete_selected(self) -> None:
        """Delete the selected nodes (skipping protected ones) or the selected link."""
        if self._selected_link is not None:
            link = self._selected_link
            self._selected_link = None
            if not self.document.remove_link(link):
                self._selected_link = link
            self.update()
            return
        ids = self.selected_ids()
        if not ids:
            return
        removed = self.document.remove_nodes(ids)
        for node_id in removed:
            self._collapsed.discard(node_id)
        skipped = [node_id for node_id in ids if node_id not in removed]
        if skipped:
            titles = ", ".join(self.document.graph.nodes[node_id].title for node_id in skipped)
            self.status.emit(f"The {titles} node{'s' if len(skipped) > 1 else ''} cannot be deleted")

    def duplicate_selected(self) -> None:
        """Duplicate the primary selected grading node (offset 32 px, no links) as the new sole selection."""
        primary = self.selected_ids()[-1] if self._selected_ids else None
        if primary is None:
            return
        node = self.document.duplicate_node(primary)
        if node is not None:
            self.select(node.id)
        else:
            self.status.emit("Only grading nodes can be duplicated")

    def refresh(self) -> None:
        """Repaint (the graph changed)."""
        self.update()

    # --- mute ---------------------------------------------------------------------------------------------------
    def _eligible_selected(self) -> list[str]:
        """The selected ids whose node exists and is not protected (Input / Output)."""
        nodes = self.document.graph.nodes
        return [node_id for node_id in self._selected_ids
                if node_id in nodes and nodes[node_id].kind not in ("input", "viewer")]

    def can_mute_selection(self) -> bool:
        """Whether at least one selected node is eligible for muting."""
        return bool(self._eligible_selected())

    def mute_action_label(self) -> str:
        """The mute action's text: `Mute` when any eligible selected node is unmuted, else `Unmute`."""
        nodes = self.document.graph.nodes
        return "Mute" if any(not nodes[node_id].muted for node_id in self._eligible_selected()) else "Unmute"

    def mute_selection(self) -> None:
        """Mute/unmute the eligible selected nodes as one undo step; the selection itself never changes."""
        eligible = self._eligible_selected()
        skipped = [node_id for node_id in self._selected_ids if node_id not in eligible]
        if skipped:
            titles = ", ".join(self.document.graph.nodes[node_id].title for node_id in skipped)
            self.status.emit(f"The {titles} node{'s' if len(skipped) > 1 else ''} cannot be muted")
        if not eligible:
            return
        nodes = self.document.graph.nodes
        self.document.set_muted_many(eligible, any(not nodes[node_id].muted for node_id in eligible))

    # --- copy / paste -------------------------------------------------------------------------------------------
    def _copy_selection(self) -> None:
        """Copy the selected non-protected nodes to the clipboard as MIME bytes and prefixed text."""
        payload = selection_payload(self.document.graph, self._selected_ids)
        if payload is None:
            self.status.emit("Nothing to copy")
            return
        text = serialize_payload(payload)
        mime = QMimeData()
        mime.setData(MIME_TYPE, text.encode("utf-8"))
        mime.setText(TEXT_PREFIX + text)
        QApplication.clipboard().setMimeData(mime)
        self._paste_count = 0
        count = len(payload["nodes"])
        message = f"Copied {count} node{'s' if count != 1 else ''}"
        copied = {node["id"] for node in payload["nodes"]}
        skipped = [node_id for node_id in self._selected_ids
                   if node_id not in copied and node_id in self.document.graph.nodes]
        if skipped:
            titles = ", ".join(self.document.graph.nodes[node_id].title for node_id in skipped)
            message += f" — skipped {titles}"
        self.status.emit(message)

    def _paste_clipboard(self) -> None:
        """Paste the clipboard's compositor payload one offset step further per paste (reset on copy)."""
        mime = QApplication.clipboard().mimeData()
        if mime is not None and mime.hasFormat(MIME_TYPE):
            try:
                text = bytes(mime.data(MIME_TYPE)).decode("utf-8")
            except UnicodeDecodeError:
                self.status.emit("Could not paste: the clipboard bytes are not valid UTF-8")
                return
        else:
            plain = mime.text() if mime is not None else ""
            if not plain.startswith(TEXT_PREFIX):
                self.status.emit("Clipboard has no compositor nodes")
                return
            text = plain[len(TEXT_PREFIX):]
        try:
            payload = parse_selection_payload(text)
        except ValueError as exc:
            self.status.emit(f"Could not paste: {exc}")
            return
        self._paste_count += 1
        fresh = self.document.paste_nodes(payload, offset=(32.0 * self._paste_count, 32.0 * self._paste_count))
        if fresh:
            self.set_selection(fresh)
        self.status.emit(f"Pasted {len(fresh)} node{'s' if len(fresh) != 1 else ''}")

    def _clipboard_has_nodes(self) -> bool:
        """Whether the system clipboard carries a compositor payload (MIME bytes or prefixed text)."""
        mime = QApplication.clipboard().mimeData()
        if mime is None:
            return False
        return mime.hasFormat(MIME_TYPE) or (mime.text() or "").startswith(TEXT_PREFIX)

    def painter_state(self, node_id: str) -> dict:
        """One node's painting state: `selected`, `muted`, `dimmed` and `collapsed`."""
        node = self.document.graph.nodes.get(node_id)
        muted = bool(node.muted) if node is not None else False
        return {"selected": node_id in self._selected_ids, "muted": muted, "dimmed": muted,
                "collapsed": self.is_collapsed(node_id)}

    # --- editing numbers --------------------------------------------------------------------------------------
    def edit_param(self, node: GraphNode, spec: ParamSpec, field: QRectF) -> None:
        """Open the inline number field over `spec`'s value (Enter / clicking away commits, Esc cancels)."""
        self._close_param_editor()
        value = float(node.params.get(spec.name, spec.default))
        editor = _ParamEditor(self)
        editor.setObjectName("compositorParamEditor")
        editor.setAlignment(Qt.AlignmentFlag.AlignRight)
        editor.setText(self._editable_number(value))
        editor.setStyleSheet(self._editor_style())
        editor.setGeometry(self._screen_rect(field).toRect())
        editor.editingFinished.connect(lambda e=editor, n=node.id, s=spec: self._commit_param_edit(e, n, s))
        editor.cancelled.connect(lambda e=editor: self._cancel_param_edit(e))
        self._param_editor = editor
        editor.show()
        editor.setFocus()
        editor.selectAll()

    def _commit_param_edit(self, editor: _ParamEditor, node_id: str, spec: ParamSpec) -> None:
        """Apply what was typed (clamped to the parameter's range) as one undo step."""
        if self._param_editor is not editor:
            return
        text = editor.text().strip()
        self._close_param_editor()
        try:
            value = float(text)
        except ValueError:
            self.status.emit(f"'{text}' is not a number")
            return
        self.document.begin_gesture()
        self.document.set_param(node_id, spec.name, spec.clamp(value))
        self.document.end_gesture()

    def _cancel_param_edit(self, editor: _ParamEditor) -> None:
        if self._param_editor is editor:
            self._close_param_editor()

    def _close_param_editor(self) -> None:
        editor = self._param_editor
        if editor is None:
            return
        self._param_editor = None
        editor.blockSignals(True)                              # hiding drops focus: do not commit again
        editor.hide()
        editor.deleteLater()

    @staticmethod
    def _editable_number(value: float) -> str:
        """A plain number for the editor (no suffix), with as many decimals as it needs."""
        return f"{value:.3f}".rstrip("0").rstrip(".")

    @staticmethod
    def _editor_style() -> str:
        ground = theme_color("canvas_bg").lighter(135)
        return (f"QLineEdit {{ background: {ground.name()}; color: {theme_color('canvas_text').name()};"
                f" border: 1px solid {theme_color('canvas_accent').name()}; border-radius: 3px;"
                f" padding: 0 3px; }}")

    # --- geometry ---------------------------------------------------------------------------------------------
    def screen_to_world(self, point: QPointF) -> QPointF:
        """Map a widget point into graph coordinates."""
        return QPointF((point.x() - self._offset.x()) / self._scale, (point.y() - self._offset.y()) / self._scale)

    def world_to_screen(self, point: QPointF) -> QPointF:
        """Map a graph point into widget coordinates."""
        return QPointF(point.x() * self._scale + self._offset.x(), point.y() * self._scale + self._offset.y())

    def _screen_rect(self, rect: QRectF) -> QRectF:
        """Map a graph-space rectangle into widget coordinates."""
        top_left = self.world_to_screen(rect.topLeft())
        return QRectF(top_left.x(), top_left.y(), rect.width() * self._scale, rect.height() * self._scale)

    def node_rect(self, node: GraphNode) -> QRectF:
        """The node's frame, honouring its collapsed state."""
        return cells.node_rect(node, self.is_collapsed(node.id))

    def _node_at(self, point: QPointF) -> GraphNode | None:
        for node in reversed(list(self.document.graph.nodes.values())):
            if self.node_rect(node).contains(point):
                return node
        return None

    def _collapse_at(self, point: QPointF) -> GraphNode | None:
        """The node whose collapse arrow is under `point` (topmost first)."""
        for node in reversed(list(self.document.graph.nodes.values())):
            if cells.collapse_rect(self.node_rect(node)).contains(point):
                return node
        return None

    def _param_value_at(self, point: QPointF) -> tuple[GraphNode, ParamSpec, QRectF] | None:
        """The node, parameter and number-field rectangle under `point` (topmost node first)."""
        for node in reversed(list(self.document.graph.nodes.values())):
            hit = cells.param_value_at(node, self.node_rect(node), point, self.is_collapsed(node.id))
            if hit is not None:
                spec, field = hit
                return node, spec, field
        return None

    def _socket_at(self, point: QPointF) -> tuple[str, str, str] | None:
        """The node, direction and socket key under `point` (graph coordinates)."""
        tolerance = SOCKET_HIT / max(self._scale, 0.5)
        for node in reversed(list(self.document.graph.nodes.values())):
            rect = self.node_rect(node)
            for (direction, key), centre in cells.socket_points(node, rect, self.is_collapsed(node.id)).items():
                if _distance(point, centre) <= tolerance:
                    return node.id, direction, key
        return None

    def _link_ends(self, link: Link) -> tuple[QPointF, QPointF] | None:
        """The two socket centres a link joins (exact sockets, so multi-port nodes read right)."""
        source = self.document.graph.nodes.get(link.source)
        target = self.document.graph.nodes.get(link.target)
        if source is None or target is None:
            return None
        start = cells.socket_point(source, self.node_rect(source), "output", link.source_socket,
                                   self.is_collapsed(source.id))
        end = cells.socket_point(target, self.node_rect(target), "input", link.target_socket,
                                 self.is_collapsed(target.id))
        if start is None or end is None:
            return None
        return start, end

    def _link_at(self, point: QPointF) -> Link | None:
        for link in self.document.graph.links:
            ends = self._link_ends(link)
            if ends is None:
                continue
            start, end = ends
            path = cells.painter_path(start, end, max(40.0, abs(end.x() - start.x()) * 0.5))
            for step in range(31):
                if _distance(point, path.pointAtPercent(step / 30)) <= LINK_HIT / max(self._scale, 0.5):
                    return link
        return None

    def _links_crossing(self, start: QPointF, end: QPointF) -> list[Link]:
        """Every wire whose painted path crosses the (straight) cut stroke."""
        crossed: list[Link] = []
        for link in self.document.graph.links:
            ends = self._link_ends(link)
            if ends is None:
                continue
            source, target = ends
            path = cells.painter_path(source, target, max(40.0, abs(target.x() - source.x()) * 0.5))
            previous = path.pointAtPercent(0.0)
            for step in range(1, 31):
                point = path.pointAtPercent(step / 30)
                if _segments_cross(start, end, previous, point):
                    crossed.append(link)
                    break
                previous = point
        return crossed

    # --- painting ---------------------------------------------------------------------------------------------
    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme_color("canvas_bg"))
        self._paint_grid(painter)
        painter.save()
        painter.translate(self._offset)
        painter.scale(self._scale, self._scale)
        self._paint_links(painter)
        self._paint_nodes(painter)
        painter.restore()
        self._paint_cut(painter)
        self._paint_zoom(painter)
        painter.end()

    def _paint_grid(self, painter: QPainter) -> None:
        painter.setPen(QPen(theme_color("canvas_grid"), 1.0))
        step = GRID * self._scale
        if step < 8:
            step *= 5
        x = self._offset.x() % step
        while x < self.width():
            painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            x += step
        y = self._offset.y() % step
        while y < self.height():
            painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
            y += step

    def _paint_links(self, painter: QPainter) -> None:
        for link in self.document.graph.links:
            ends = self._link_ends(link)
            if ends is None:
                continue
            start, end = ends
            cells.paint_link(painter, start, end, link == self._selected_link or link == self._hover_link)
        if self._link_drag is not None:
            source_id, socket = self._link_drag
            source = self.document.graph.nodes.get(source_id)
            if source is not None:
                start = cells.socket_point(source, self.node_rect(source), "output", socket,
                                           self.is_collapsed(source.id))
                if start is not None:
                    end = self._link_cursor
                    painter.setPen(QPen(theme_color("canvas_accent"), 1.6, Qt.PenStyle.DashLine))
                    painter.drawPath(cells.painter_path(start, end, max(40.0, abs(end.x() - start.x()) * 0.5)))

    def _paint_nodes(self, painter: QPainter) -> None:
        for node in self.document.graph.nodes.values():
            collapsed = self.is_collapsed(node.id)
            rect = self.node_rect(node)
            image = self._viewer_images.get(node.id) if node.kind == "viewer" else None
            cells.paint_node(painter, node, rect, node.id in self._selected_ids, image, self._path, collapsed)
            connected_in = {link.target_socket for link in self.document.graph.links if link.target == node.id}
            connected_out = {link.source_socket for link in self.document.graph.links if link.source == node.id}
            for spec in node.inputs:
                centre = cells.socket_point(node, rect, "input", spec.key, collapsed)
                if centre is not None:
                    cells.paint_socket(painter, centre, spec.key in connected_in, spec.type)
            for spec in node.outputs:
                centre = cells.socket_point(node, rect, "output", spec.key, collapsed)
                if centre is not None:
                    cells.paint_socket(painter, centre, spec.key in connected_out, spec.type)

    def _paint_cut(self, painter: QPainter) -> None:
        if not self._cutting:
            return
        painter.setPen(QPen(theme_color("canvas_accent"), 1.6, Qt.PenStyle.DashLine))
        painter.drawLine(self.world_to_screen(self._cut_start), self.world_to_screen(self._cut_current))

    def _paint_zoom(self, painter: QPainter) -> None:
        font = QFont(painter.font())
        font.setPointSizeF(max(6.5, font.pointSizeF() - 1.5))
        painter.setFont(font)
        painter.setPen(theme_color("canvas_text").darker(125))
        painter.drawText(self.rect().adjusted(0, 0, -8, -6), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                         f"{round(self._scale * 100)}%")

    # --- mouse ------------------------------------------------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        world = self.screen_to_world(event.position())
        if event.button() == Qt.MouseButton.MiddleButton:
            self._start_pan(event.position())
            return
        if event.button() == Qt.MouseButton.RightButton:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self._right_press = QPointF(event.position())
                self._cut_start = self._cut_current = world
                self._cutting = False
                self.update()
            else:
                self._context_menu(event.position())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        arrow = self._collapse_at(world)
        if arrow is not None:
            self.select(arrow.id)
            self.toggle_collapsed(arrow.id)
            return
        for node in reversed(list(self.document.graph.nodes.values())):
            rect = self.node_rect(node)
            collapsed = self.is_collapsed(node.id)
            edit = cells.param_value_at(node, rect, world, collapsed)
            if edit is not None:
                spec, field = edit
                self.select(node.id)
                self.edit_param(node, spec, field)          # the number field is a button, not part of the slider
                return
            hit = cells.param_at(node, rect, world, collapsed)
            if hit is not None:
                spec, track = hit
                self.select(node.id)
                self.document.begin_gesture()
                fraction = spec.fraction(cells.value_at_x(spec, track, world.x()))
                fine = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                self._drag_param = _ParamDrag(node.id, spec, track, world.x(), fraction, fine)
                self.document.set_param(node.id, spec.name, spec.value_at(fraction))
                return
        input_node = self.document.graph.input_node()
        if (input_node is not None and not self.is_collapsed(input_node.id)
                and cells.browse_rect(self.node_rect(input_node)).contains(world)):
            self.select(input_node.id)
            self.browse_requested.emit()
            return
        socket = self._socket_at(world)
        if socket is not None:
            node_id, direction, key = socket
            if direction == "output":
                self._link_drag = (node_id, key)
            else:
                link = self.document.graph.incoming(node_id, key)
                if link is not None:                       # grab the wire by its input end and re-route it
                    self._link_gesture = True
                    self.document.begin_gesture()
                    self.document.disconnect(node_id, key)
                    self._link_drag = (link.source, link.source_socket)
            self._link_cursor = world
            self.update()
            return
        link = self._link_at(world)
        if link is not None:
            self.select_link(link)
            return
        node = self._node_at(world)
        if node is not None:
            modifiers = event.modifiers()
            ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
            shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
            ids = self.selected_ids()
            if node.id in ids:
                ids = [node_id for node_id in ids if node_id != node.id]
                if not ctrl:                          # plain or Shift click on a member: promote to primary
                    ids.append(node.id)
            elif ctrl or shift:                       # Ctrl / Shift click: append the id as the new primary
                ids.append(node.id)
            else:                                     # plain click on a non-member: select only this node
                ids = [node.id]
            self._set_selected(ids)
            nodes = self.document.graph.nodes
            self._drag_node = node.id
            self._drag_origin = {node_id: (nodes[node_id].x, nodes[node_id].y)
                                 for node_id in ids if node_id in nodes}
            self._drag_start_world = QPointF(world)
            self._node_drag_start = QPointF(event.position())
            self._drag_moved = False
            self._hover_link = None
            self.document.begin_gesture()
            return
        self.select(None)
        self._start_pan(event.position())

    def _start_pan(self, position: QPointF) -> None:
        self._panning = True
        self._pan_start = QPointF(position)
        self._offset_start = QPointF(self._offset)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        position = event.position()
        world = self.screen_to_world(position)
        if self._right_press is not None:
            travelled = (position - self._right_press).manhattanLength()
            if not self._cutting and travelled >= QApplication.startDragDistance():
                self._cutting = True
            if self._cutting:
                self._cut_current = world
                self.update()
            return
        if self._drag_param is not None:
            self._move_param(world.x(), bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
            return
        if self._drag_node is not None:
            if (position - self._node_drag_start).manhattanLength() >= QApplication.startDragDistance():
                self._drag_moved = True
            candidate = self._splice_candidate(self._drag_node, world)
            if candidate != self._hover_link:
                self._hover_link = candidate
                self.update()
            return
        if self._link_drag is not None:
            self._link_cursor = world
            self.update()
            return
        if self._panning:
            delta = position - self._pan_start
            self._offset = self._offset_start + delta
            self.update()
            return
        over_value = self._param_value_at(world) is not None
        self.setCursor(Qt.CursorShape.IBeamCursor if over_value else Qt.CursorShape.ArrowCursor)

    def _move_param(self, world_x: float, fine: bool) -> None:
        """Drag the active slider; Ctrl re-anchors it and then moves ten times more slowly."""
        drag = self._drag_param
        if drag is None:
            return
        node = self.document.graph.nodes.get(drag.node_id)
        if node is None:
            return
        if fine != drag.fine:                              # Ctrl pressed / released mid-drag: continue from here
            drag.anchor_x = world_x
            drag.anchor_fraction = drag.spec.fraction(float(node.params.get(drag.spec.name, drag.spec.default)))
            drag.fine = fine
        width = max(1.0, drag.track.width())
        fraction = drag.anchor_fraction + (world_x - drag.anchor_x) / width * (FINE_SLIDER if fine else 1.0)
        clamped = min(1.0, max(0.0, fraction))
        if clamped != fraction:                            # run into an end: reversing responds at once
            drag.anchor_x = world_x
            drag.anchor_fraction = clamped
        self.document.set_param(drag.node_id, drag.spec.name, drag.spec.value_at(clamped))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton and self._right_press is not None:
            press = self._right_press
            self._right_press = None
            if self._cutting:
                self._cutting = False
                self._cut_links(self.screen_to_world(press), self.screen_to_world(event.position()))
                self.update()
            else:
                self._context_menu(press)
            return
        if self._drag_param is not None:
            self.document.end_gesture()
            self._drag_param = None
            return
        if self._drag_node is not None:
            node_id = self._drag_node
            moved = self._drag_moved
            self._drag_node = None
            self._drag_moved = False
            self._hover_link = None
            if moved:
                world = self.screen_to_world(event.position())
                dx = world.x() - self._drag_start_world.x()
                dy = world.y() - self._drag_start_world.y()
                self.document.move_nodes({node_id: (x + dx, y + dy)
                                          for node_id, (x, y) in self._drag_origin.items()})
                self._finish_node_drag(node_id, world)
            self.update()
            self.document.end_gesture()
            return
        if self._link_drag is not None:
            world = self.screen_to_world(event.position())
            self._finish_link(world)
            return
        if self._panning:
            self._panning = False
            self.unsetCursor()

    def _finish_link(self, world: QPointF) -> None:
        drag = self._link_drag
        self._link_drag = None
        if drag is not None:
            source_id, source_socket = drag
            drop = self._socket_at(world)
            if drop is not None and drop[1] == "input":
                target_id, target_socket = drop[0], drop[2]
            else:
                target = self._node_at(world)
                target_id = target.id if target is not None else None
                target_socket = self._best_input(target, source_id, source_socket) if target is not None else None
            if target_id is not None and target_id != source_id and target_socket is not None:
                try:
                    self.document.connect(source_id, target_id, source_socket, target_socket)
                except ValueError as exc:
                    self.status.emit(str(exc))
            elif target_id is not None and target_id != source_id:
                self.status.emit("That node has no compatible input socket")
        if self._link_gesture:
            self.document.end_gesture()
            self._link_gesture = False
        self.update()

    def _best_input(self, target: GraphNode, source_id: str, source_socket: str) -> str | None:
        """The input socket a wire from `source_id` should land on when dropped on the node body.

        The first *free* compatible input wins (so a Mix node takes the foreground, then the
        background); with every required input already wired, the primary input is replaced.
        """
        source = self.document.graph.nodes.get(source_id)
        output = source.spec.output(source_socket) if source is not None else None
        if output is None:
            return None
        compatible = [spec for spec in target.inputs if sockets_compatible(output.type, spec.type)]
        if not compatible:
            return None
        for spec in compatible:
            if self.document.graph.incoming(target.id, spec.key) is None:
                return spec.key
        return compatible[0].key

    def _splice_candidate(self, node_id: str, world: QPointF) -> Link | None:
        """The wire that dropping this node at `world` would splice it into, if any."""
        node = self.document.graph.nodes.get(node_id)
        if node is None or not node.spec.splices_into_a_wire:
            return None
        if self.document.graph.source_of(node_id) is not None:
            return None
        hit = self._node_at(world)
        if hit is not None and hit.id != node_id:
            return None
        link = self._link_at(world)
        if link is None or node_id in (link.source, link.target):
            return None
        return link

    def _finish_node_drag(self, node_id: str, world: QPointF) -> None:
        """Splice a just-dropped, still-unwired node into the wire under the pointer (one drag gesture)."""
        link = self._splice_candidate(node_id, world)
        if link is None:
            return
        if self.document.splice_on_link(link, node_id):
            self.select(node_id)
        else:
            self.status.emit("Could not insert that node on the link")

    def _cut_links(self, start: QPointF, end: QPointF) -> int:
        """Cut every wire the stroke crosses in one undo step; returns how many were cut."""
        links = self._links_crossing(start, end)
        if not links:
            self.status.emit("No links cut")
            return 0
        if self._selected_link in links:
            self._selected_link = None
        count = self.document.remove_links(links)
        self.status.emit(f"Cut {count} link{'s' if count != 1 else ''}")
        return count

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            world = self.screen_to_world(event.position())
            if self._collapse_at(world) is None:          # the arrow already toggled on the first press
                node = self._node_at(world)
                if node is not None and cells.header_rect(self.node_rect(node)).contains(world):
                    self.select(node.id)
                    self.toggle_collapsed(node.id)
                    return
            target = self._param_value_at(world)
            if target is not None:
                self.select(target[0].id)
                self.edit_param(*target)
                return
            if self._node_at(world) is None:
                self.add_requested.emit(world)

    def wheelEvent(self, event: QWheelEvent) -> None:
        steps = event.angleDelta().y() / 120.0
        if not steps:
            return
        before = self.screen_to_world(event.position())
        self._scale = min(MAX_SCALE, max(MIN_SCALE, self._scale * (ZOOM_STEP ** steps)))
        self._offset = event.position() - QPointF(before.x() * self._scale, before.y() * self._scale)
        self.update()
        event.accept()

    def leaveEvent(self, event) -> None:
        self.unsetCursor()
        super().leaveEvent(event)

    # --- keys -------------------------------------------------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif key == Qt.Key.Key_M and not ctrl and not shift:
            self.mute_selection()                         # the canvas only: a text field keeps typing M
        elif key == Qt.Key.Key_Escape:
            if self._right_press is not None:
                self._right_press = None
                self._cutting = False
                self.update()
            elif self._link_drag is not None:
                self._link_drag = None
                if self._link_gesture:
                    self.document.end_gesture()
                    self._link_gesture = False
                self.update()
        elif ctrl and key == Qt.Key.Key_Z:
            self.document.undo() if not shift else self.document.redo()
        elif ctrl and key == Qt.Key.Key_D:
            self.duplicate_selected()
        elif ctrl and key == Qt.Key.Key_C:
            self._copy_selection()                         # canvas-only: a text field keeps its own Ctrl+C
        elif ctrl and key == Qt.Key.Key_V:
            self._paste_clipboard()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    # --- context menu -----------------------------------------------------------------------------------------
    def _context_menu(self, position: QPointF) -> None:
        world = self.screen_to_world(position)
        node = self._node_at(world)
        link = None if node is not None else self._link_at(world)
        menu = QMenu(self)
        if node is not None:
            self.select(node.id)
            if self.is_collapsed(node.id):
                menu.addAction("Expand Node", lambda: self.set_collapsed(node.id, False))
            else:
                menu.addAction("Collapse Node", lambda: self.set_collapsed(node.id, True))
            menu.addSeparator()
            if node.removable:
                menu.addAction("Duplicate", self.duplicate_selected)
            if self.document.can_remove(node.id):
                menu.addAction("Delete", self.delete_selected)
            elif not node.removable or node.kind == "viewer":
                action = menu.addAction(f"The {node.title} node cannot be deleted")
                action.setEnabled(False)
            mute = menu.addAction(self.mute_action_label(), self.mute_selection)
            mute.setEnabled(self.can_mute_selection())
            copy_action = menu.addAction("Copy", self._copy_selection)
            copy_action.setEnabled(selection_payload(self.document.graph, self._selected_ids) is not None)
            paste_action = menu.addAction("Paste", self._paste_clipboard)
            paste_action.setEnabled(self._clipboard_has_nodes())
            save_effect = menu.addAction("Save Selection as Effect…",
                                         lambda: self.save_selection_effect_requested.emit())
            save_effect.setEnabled(bool(self._selected_ids))
        elif link is not None:
            self.select_link(link)
            menu.addAction("Delete link", lambda: self._delete_link(link))
        else:
            menu.addAction("Add node…", lambda: self.add_requested.emit(world))
        if callable(getattr(menu, "addMenu", None)):
            if callable(getattr(menu, "addSeparator", None)):
                menu.addSeparator()
            effects = menu.addMenu("Effects")
            has_link = self._selected_link is not None
            for fragment in builtin_effects():
                action = effects.addAction(fragment.title)
                action.setData(fragment.name)
                action.setEnabled(has_link)
                action.triggered.connect(lambda _checked=False, chosen=fragment:
                                         self.effect_requested.emit(chosen))
            if callable(getattr(effects, "addSeparator", None)):
                effects.addSeparator()
            import_action = effects.addAction("Import Effect…")
            import_action.setEnabled(has_link)
            import_action.triggered.connect(lambda _checked=False: self.import_effect_requested.emit())
        menu.exec(self.mapToGlobal(position.toPoint()))

    def _delete_link(self, link: Link) -> None:
        selected = self._selected_link == link
        if selected:
            self._selected_link = None
        if not self.document.remove_link(link):
            if selected:
                self._selected_link = link
        self.update()


def _distance(a: QPointF, b: QPointF) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def _segments_cross(a: QPointF, b: QPointF, c: QPointF, d: QPointF) -> bool:
    """Whether segment a–b crosses segment c–d (a shared endpoint counts as a cut)."""
    def side(origin: QPointF, first: QPointF, second: QPointF) -> float:
        return ((first.x() - origin.x()) * (second.y() - origin.y())
                - (first.y() - origin.y()) * (second.x() - origin.x()))

    d1, d2 = side(c, d, a), side(c, d, b)
    d3, d4 = side(a, b, c), side(a, b, d)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return True
    return (_on_segment(c, d, a) or _on_segment(c, d, b)
            or _on_segment(a, b, c) or _on_segment(a, b, d))


def _on_segment(a: QPointF, b: QPointF, point: QPointF) -> bool:
    """Whether `point` lies on the line through a–b and between them (within a small tolerance)."""
    cross = (b.x() - a.x()) * (point.y() - a.y()) - (b.y() - a.y()) * (point.x() - a.x())
    if abs(cross) > 1e-9:
        return False
    return (min(a.x(), b.x()) - 1e-9 <= point.x() <= max(a.x(), b.x()) + 1e-9
            and min(a.y(), b.y()) - 1e-9 <= point.y() <= max(a.y(), b.y()) + 1e-9)


__all__ = ["GraphCanvas", "MIN_SCALE", "MAX_SCALE"]
