"""The compositor canvas: a painted node graph (grid, wires, draggable nodes, sliders, pan and zoom).

A plain painted `QWidget` with explicit mouse handling and the pure-Python graph behind it — the
same idiom as `widgets/timeline.py`.  It never owns the graph: it calls the `CompositorDocument`,
which records gesture-level undo, and reports what the window needs through signals.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QImage, QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QMenu, QWidget

from ...compositor.document import CompositorDocument
from ...compositor.graph import GraphNode, Link
from ...widgets.theming import theme_color
from . import nodes as cells

MIN_SCALE, MAX_SCALE = 0.3, 2.5
GRID = 40.0
GRID_MAJOR = 200.0
SOCKET_HIT = 9.0
LINK_HIT = 6.0
ZOOM_STEP = 1.25


class GraphCanvas(QWidget):
    """The painted graph (see the module docstring).

    Signals:
        selection_changed(object): The selected node id, or None.
        add_requested(): Double-clicked empty canvas (the window shows the Add menu).
        browse_requested(): The input node's Browse button was clicked.
        status(str): A one-line remark for the status bar.
    """
    selection_changed = Signal(object)
    add_requested = Signal()
    browse_requested = Signal()
    status = Signal(str)

    def __init__(self, document: CompositorDocument, parent: QWidget | None = None):
        super().__init__(parent)
        self.document = document
        self._scale = 1.0
        self._offset = QPointF(40.0, 40.0)
        self._path = ""
        self._viewer_image: QImage | None = None
        self._selected: str | None = None
        self._selected_link: Link | None = None
        self._drag_node: str | None = None
        self._drag_offset = QPointF()
        self._drag_param: tuple[str, object, QRectF] | None = None
        self._link_drag: str | None = None
        self._link_cursor = QPointF()
        self._link_gesture = False
        self._panning = False
        self._pan_start = QPointF()
        self._offset_start = QPointF()
        self.setMinimumSize(420, 320)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        document.add_listener(self.update)

    # --- data -------------------------------------------------------------------------------------------------
    def set_path(self, path: str) -> None:
        """Show this source path in the input node."""
        self._path = path
        self.update()

    def set_viewer_image(self, image: QImage | None) -> None:
        """Show this composite in the Output node (None = nothing / unwired)."""
        self._viewer_image = image
        self.update()

    @property
    def selected(self) -> str | None:
        """The selected node id, if any."""
        return self._selected

    def select(self, node_id: str | None) -> None:
        """Select a node (None clears the selection and the selected link)."""
        if node_id != self._selected:
            self._selected = node_id
            self._selected_link = None
            self.selection_changed.emit(node_id)
            self.update()

    def add_node(self, kind: str) -> GraphNode | None:
        """Add a node near the middle of the view and select it."""
        centre = self.screen_to_world(QPointF(self.width() / 2, self.height() / 2))
        offset = 24.0 * (len(self.document.graph.nodes) % 5)
        node = self.document.add_node(kind, centre.x() - 150 + offset, centre.y() - 60 + offset)
        if node is not None:
            self.select(node.id)
        return node

    def delete_selected(self) -> None:
        """Delete the selected node (unless protected) or link."""
        if self._selected_link is not None:
            if self.document.remove_link(self._selected_link):
                self._selected_link = None
                self.update()
            return
        if self._selected is None:
            return
        node = self.document.graph.nodes.get(self._selected)
        if node is None:
            return
        if not node.removable:
            self.status.emit(f"The {node.title} node cannot be deleted")
            return
        if self.document.remove_node(node.id):
            self._selected = None
            self.selection_changed.emit(None)

    def duplicate_selected(self) -> None:
        """Duplicate the selected grading node."""
        if self._selected is None:
            return
        node = self.document.duplicate_node(self._selected)
        if node is not None:
            self.select(node.id)
        else:
            self.status.emit("Only grading nodes can be duplicated")

    def refresh(self) -> None:
        """Repaint (the graph changed)."""
        self.update()

    # --- geometry ---------------------------------------------------------------------------------------------
    def screen_to_world(self, point: QPointF) -> QPointF:
        """Map a widget point into graph coordinates."""
        return QPointF((point.x() - self._offset.x()) / self._scale, (point.y() - self._offset.y()) / self._scale)

    def world_to_screen(self, point: QPointF) -> QPointF:
        """Map a graph point into widget coordinates."""
        return QPointF(point.x() * self._scale + self._offset.x(), point.y() * self._scale + self._offset.y())

    def _node_at(self, point: QPointF) -> GraphNode | None:
        for node in reversed(list(self.document.graph.nodes.values())):
            if cells.node_rect(node).contains(point):
                return node
        return None

    def _socket_at(self, point: QPointF) -> tuple[str, str] | None:
        for node in reversed(list(self.document.graph.nodes.values())):
            rect = cells.node_rect(node)
            for kind, centre in cells.sockets(node, rect).items():
                if centre is not None and _distance(point, centre) <= SOCKET_HIT / max(self._scale, 0.5):
                    return node.id, kind
        return None

    def _link_at(self, point: QPointF) -> Link | None:
        for link in self.document.graph.links:
            source = self.document.graph.nodes.get(link.source)
            target = self.document.graph.nodes.get(link.target)
            if source is None or target is None:
                continue
            start = cells.sockets(source, cells.node_rect(source))["output"]
            end = cells.sockets(target, cells.node_rect(target))["input"]
            if start is None or end is None:
                continue
            path = cells.painter_path(start, end, max(40.0, abs(end.x() - start.x()) * 0.5))
            for step in range(31):
                if _distance(point, path.pointAtPercent(step / 30)) <= LINK_HIT / max(self._scale, 0.5):
                    return link
        return None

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
            source = self.document.graph.nodes.get(link.source)
            target = self.document.graph.nodes.get(link.target)
            if source is None or target is None:
                continue
            start = cells.sockets(source, cells.node_rect(source))["output"]
            end = cells.sockets(target, cells.node_rect(target))["input"]
            if start is not None and end is not None:
                cells.paint_link(painter, start, end, link == self._selected_link)
        if self._link_drag is not None:
            source = self.document.graph.nodes.get(self._link_drag)
            if source is not None:
                start = cells.sockets(source, cells.node_rect(source))["output"]
                if start is not None:
                    end = self._link_cursor
                    painter.setPen(QPen(theme_color("canvas_accent"), 1.6, Qt.PenStyle.DashLine))
                    painter.drawPath(cells.painter_path(start, end, max(40.0, abs(end.x() - start.x()) * 0.5)))

    def _paint_nodes(self, painter: QPainter) -> None:
        for node in self.document.graph.nodes.values():
            rect = cells.node_rect(node)
            image = self._viewer_image if node.kind == "viewer" else None
            cells.paint_node(painter, node, rect, node.id == self._selected, image, self._path)
            socket_positions = cells.sockets(node, rect)
            has_input = self.document.graph.source_of(node.id) is not None
            has_output = any(link.source == node.id for link in self.document.graph.links)
            if socket_positions["input"] is not None:
                cells.paint_socket(painter, socket_positions["input"], has_input)
            if socket_positions["output"] is not None:
                cells.paint_socket(painter, socket_positions["output"], has_output)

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
            self._context_menu(event.position())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        for node in reversed(list(self.document.graph.nodes.values())):
            hit = cells.param_at(node, cells.node_rect(node), world)
            if hit is not None:
                spec, track = hit
                self.select(node.id)
                self.document.begin_gesture()
                self._drag_param = (node.id, spec, track)
                self.document.set_param(node.id, spec.name, cells.value_at_x(spec, track, world.x()))
                return
        input_node = self.document.graph.input_node()
        if input_node is not None and cells.browse_rect(cells.node_rect(input_node)).contains(world):
            self.select(input_node.id)
            self.browse_requested.emit()
            return
        socket = self._socket_at(world)
        if socket is not None:
            node_id, kind = socket
            if kind == "output":
                self._link_drag = node_id
            else:
                link = self.document.graph.incoming(node_id)
                if link is not None:
                    self._link_gesture = True
                    self.document.begin_gesture()
                    self.document.disconnect(node_id)
                    self._link_drag = link.source
            self._link_cursor = world
            self.update()
            return
        link = self._link_at(world)
        if link is not None:
            self._selected = None
            self._selected_link = link
            self.selection_changed.emit(None)
            self.update()
            return
        node = self._node_at(world)
        if node is not None:
            self.select(node.id)
            self._drag_node = node.id
            self._drag_offset = QPointF(world.x() - node.x, world.y() - node.y)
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
        if self._drag_param is not None:
            node_id, spec, track = self._drag_param
            self.document.set_param(node_id, spec.name, cells.value_at_x(spec, track, world.x()))
            return
        if self._drag_node is not None:
            node = self.document.graph.nodes.get(self._drag_node)
            if node is not None:
                self.document.move_node(node.id, world.x() - self._drag_offset.x(), world.y() - self._drag_offset.y())
            return
        if self._link_drag is not None:
            self._link_cursor = world
            self.update()
            return
        if self._panning:
            delta = position - self._pan_start
            self._offset = self._offset_start + delta
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_param is not None:
            self.document.end_gesture()
            self._drag_param = None
            return
        if self._drag_node is not None:
            self.document.end_gesture()
            self._drag_node = None
            return
        if self._link_drag is not None:
            world = self.screen_to_world(event.position())
            self._finish_link(world)
            return
        if self._panning:
            self._panning = False
            self.unsetCursor()

    def _finish_link(self, world: QPointF) -> None:
        source = self._link_drag
        self._link_drag = None
        target = self._node_at(world)
        if source is not None and target is not None and target.id != source:
            try:
                self.document.connect(source, target.id)
            except ValueError as exc:
                self.status.emit(str(exc))
        if self._link_gesture:
            self.document.end_gesture()
            self._link_gesture = False
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            world = self.screen_to_world(event.position())
            if self._node_at(world) is None:
                self.add_requested.emit()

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
        elif key == Qt.Key.Key_Escape:
            if self._link_drag is not None:
                self._link_drag = None
                if self._link_gesture:
                    self.document.end_gesture()
                    self._link_gesture = False
                self.update()
        elif ctrl and key == Qt.Key.Key_Z:
            self.document.undo() if not shift else self.document.redo()
        elif ctrl and key == Qt.Key.Key_D:
            self.duplicate_selected()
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
            if node.removable:
                menu.addAction("Duplicate", self.duplicate_selected)
                menu.addAction("Delete", self.delete_selected)
            else:
                action = menu.addAction(f"The {node.title} node cannot be deleted")
                action.setEnabled(False)
        elif link is not None:
            menu.addAction("Delete link", lambda: self._delete_link(link))
        else:
            menu.addAction("Add node…", self.add_requested.emit)
        menu.exec(position.toPoint())

    def _delete_link(self, link: Link) -> None:
        if self.document.remove_link(link):
            self._selected_link = None
            self.update()


def _distance(a: QPointF, b: QPointF) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


__all__ = ["GraphCanvas", "MIN_SCALE", "MAX_SCALE"]
