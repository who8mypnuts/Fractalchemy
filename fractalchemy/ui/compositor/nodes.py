"""Painting helpers for the compositor's node cells.

The canvas is a painted widget (the house idiom used by `timeline.py`), so a node is a rounded
frame with a title, its parameter sliders and its sockets — drawn here, hit-tested by `canvas.py`.
The viewer's composite image and the input's path are drawn into their cells.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from ...compositor.graph import GraphNode
from ...compositor.nodes import NODE_KINDS, ParamSpec
from ...widgets.theming import theme_color

NODE_WIDTH = 184.0
HEADER = 28.0
ROW = 25.0
PAD = 10.0
SOCKET_RADIUS = 5.0
INPUT_WIDTH, INPUT_HEIGHT = 250.0, 82.0
VIEWER_WIDTH, VIEWER_HEIGHT = 300.0, 250.0
BROWSE_HEIGHT = 22.0
CORNER = 8.0
SLIDER_LEFT = 62.0
SLIDER_RIGHT = 52.0
VALUE_WIDTH = 46.0


def node_size(node: GraphNode) -> tuple[float, float]:
    """The world-space (width, height) of a node's frame."""
    if node.kind == "input":
        return INPUT_WIDTH, INPUT_HEIGHT
    if node.kind == "viewer":
        return VIEWER_WIDTH, VIEWER_HEIGHT
    rows = len(NODE_KINDS.get(node.kind, NODE_KINDS["exposure"]).params)
    return NODE_WIDTH, HEADER + PAD + rows * ROW + PAD


def node_rect(node: GraphNode) -> QRectF:
    """The node's world-space frame."""
    width, height = node_size(node)
    return QRectF(node.x, node.y, width, height)


def sockets(node: GraphNode, rect: QRectF) -> dict[str, QPointF | None]:
    """The input / output socket centres (the input node has no input, the viewer no output)."""
    y = rect.center().y()
    return {
        "input": None if node.kind == "input" else QPointF(rect.left(), y),
        "output": None if node.kind == "viewer" else QPointF(rect.right(), y),
    }


def param_specs(node: GraphNode) -> tuple[ParamSpec, ...]:
    """The node kind's parameters (empty for input / viewer)."""
    return NODE_KINDS.get(node.kind, NODE_KINDS["exposure"]).params


def param_row_rect(rect: QRectF, index: int) -> QRectF:
    """The whole row of parameter `index` (label, track and value)."""
    return QRectF(rect.left() + PAD, rect.top() + HEADER + PAD + index * ROW, rect.width() - 2 * PAD, ROW)


def param_track_rect(rect: QRectF, index: int) -> QRectF:
    """The slider track of parameter `index`."""
    row = param_row_rect(rect, index)
    return QRectF(row.left() + SLIDER_LEFT, row.center().y() - 2.0,
                  max(20.0, row.width() - SLIDER_LEFT - SLIDER_RIGHT), 4.0)


def param_at(node: GraphNode, rect: QRectF, pos: QPointF) -> tuple[ParamSpec, QRectF] | None:
    """The parameter whose row contains `pos`, with its track rectangle."""
    for index, spec in enumerate(param_specs(node)):
        if param_row_rect(rect, index).contains(pos):
            return spec, param_track_rect(rect, index)
    return None


def value_at_x(spec: ParamSpec, track: QRectF, x: float) -> float:
    """The parameter value under screen / world x on `track`."""
    fraction = (x - track.left()) / max(1.0, track.width())
    return spec.value_at(fraction)


def browse_rect(rect: QRectF) -> QRectF:
    """The input node's *Browse…* button."""
    return QRectF(rect.right() - PAD - 78.0, rect.bottom() - PAD - BROWSE_HEIGHT, 78.0, BROWSE_HEIGHT)


def paint_node(painter: QPainter, node: GraphNode, rect: QRectF, selected: bool, image: QImage | None,
               path: str = "") -> None:
    """Draw one node (world coordinates are already mapped by the painter)."""
    ground = theme_color("canvas_bg")
    text = theme_color("canvas_text")
    accent = theme_color("canvas_accent")
    body = ground.lighter(128)
    painter.setPen(QPen(accent if selected else theme_color("border"), 2.0 if selected else 1.2))
    painter.setBrush(body)
    painter.drawRoundedRect(rect, CORNER, CORNER)

    header = QRectF(rect.left(), rect.top(), rect.width(), HEADER)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(ground.lighter(155 if selected else 142))
    painter.drawRoundedRect(header, CORNER, CORNER)
    painter.drawRect(QRectF(header.left(), header.bottom() - CORNER, header.width(), CORNER))

    font = QFont(painter.font())
    font.setBold(True)
    font.setPointSizeF(max(7.0, font.pointSizeF()))
    painter.setFont(font)
    painter.setPen(text)
    painter.drawText(header.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, node.title)
    font.setBold(False)
    painter.setFont(font)

    if node.kind == "input":
        _paint_input(painter, rect, text, path)
    elif node.kind == "viewer":
        _paint_viewer(painter, rect, image, text, ground)
    else:
        _paint_params(painter, node, rect, text, accent, ground)


def _paint_input(painter: QPainter, rect: QRectF, text: QColor, path: str) -> None:
    painter.setPen(text)
    area = QRectF(rect.left() + PAD, rect.top() + HEADER + 6, rect.width() - 2 * PAD, 18)
    painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Source image from disk")
    shown = painter.fontMetrics().elidedText(path or "No file — use Browse…", Qt.TextElideMode.ElideMiddle,
                                              int(rect.width() - 2 * PAD))
    painter.setPen(text.darker(120))
    painter.drawText(QRectF(area.left(), area.bottom(), area.width(), 18),
                     Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, shown)
    button = browse_rect(rect)
    painter.setBrush(theme_color("button"))
    painter.setPen(QPen(theme_color("border"), 1.0))
    painter.drawRoundedRect(button, 5, 5)
    painter.setPen(theme_color("button_text"))
    painter.drawText(button, Qt.AlignmentFlag.AlignCenter, "Browse…")


def _paint_viewer(painter: QPainter, rect: QRectF, image: QImage | None, text: QColor, ground: QColor) -> None:
    area = rect.adjusted(PAD, HEADER + 6, -PAD, -PAD)
    painter.fillRect(area, ground.darker(120))
    if image is None or image.isNull():
        painter.setPen(text)
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "No input")
        return
    target = fit_rect(area, image.width(), image.height())
    painter.drawImage(target, image)


def fit_rect(area: QRectF, width: int, height: int) -> QRectF:
    """The largest rect with `width / height` centred in `area`."""
    if width <= 0 or height <= 0:
        return area
    scale = min(area.width() / width, area.height() / height)
    w, h = width * scale, height * scale
    return QRectF(area.center().x() - w / 2, area.center().y() - h / 2, w, h)


def _paint_params(painter: QPainter, node: GraphNode, rect: QRectF, text: QColor, accent: QColor,
                  ground: QColor) -> None:
    for index, spec in enumerate(param_specs(node)):
        row = param_row_rect(rect, index)
        value = float(node.params.get(spec.name, spec.default))
        painter.setPen(text)
        label = QRectF(row.left(), row.top(), SLIDER_LEFT - 4, row.height())
        painter.drawText(label, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, spec.label)
        track = param_track_rect(rect, index)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ground.lighter(180))
        painter.drawRoundedRect(track, 2, 2)
        fraction = spec.fraction(value)
        filled = QRectF(track.left(), track.top(), track.width() * fraction, track.height())
        painter.setBrush(accent)
        painter.drawRoundedRect(filled, 2, 2)
        knob = QPointF(track.left() + track.width() * fraction, track.center().y())
        painter.setBrush(accent.lighter(130))
        painter.drawEllipse(knob, 4.5, 4.5)
        painter.setPen(text)
        value_rect = QRectF(row.right() - VALUE_WIDTH, row.top(), VALUE_WIDTH, row.height())
        painter.drawText(value_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                         f"{value:.2f}{spec.suffix}")


def paint_socket(painter: QPainter, point: QPointF, filled: bool) -> None:
    """Draw an input / output socket."""
    colour = theme_color("canvas_accent")
    painter.setPen(QPen(colour.darker(140), 1.2))
    painter.setBrush(colour if filled else theme_color("canvas_bg"))
    painter.drawEllipse(point, SOCKET_RADIUS, SOCKET_RADIUS)


def paint_link(painter: QPainter, source: QPointF, target: QPointF, selected: bool) -> None:
    """Draw one cubic wire from a source socket to a target socket."""
    colour = theme_color("canvas_accent") if selected else theme_color("canvas_text").darker(135)
    painter.setPen(QPen(colour, 2.4 if selected else 1.8))
    dx = max(40.0, abs(target.x() - source.x()) * 0.5)
    path = painter_path(source, target, dx)
    painter.drawPath(path)


def painter_path(source: QPointF, target: QPointF, dx: float):
    """The cubic path of a wire (kept here so the canvas can draw the in-progress one too)."""
    from PySide6.QtGui import QPainterPath

    path = QPainterPath(source)
    path.cubicTo(QPointF(source.x() + dx, source.y()), QPointF(target.x() - dx, target.y()), target)
    return path


__all__ = ["NODE_WIDTH", "HEADER", "ROW", "PAD", "SOCKET_RADIUS", "node_size", "node_rect", "sockets", "param_specs",
           "param_row_rect", "param_track_rect", "param_at", "value_at_x", "browse_rect", "paint_node", "paint_socket",
           "paint_link", "painter_path", "fit_rect"]
