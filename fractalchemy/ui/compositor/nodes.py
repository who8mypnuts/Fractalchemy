"""Painting helpers for the compositor's node cells.

The canvas is a painted widget (the house idiom used by `timeline.py`), so a node is a rounded frame
with a title, its parameter rows and its typed sockets — drawn here, hit-tested by `canvas.py`.
Input sockets stack down the left edge and outputs down the right; each carries a colour for its
socket type, so an image socket, a matte socket and a value socket are told apart at a glance.
The viewer's composite image and the input's path are drawn into their cells.

Only the first few parameters get an inline slider (a node taller than the screen is useless); the
Selected Node panel edits every parameter, including the non-numeric ones (enums, colours, paths).
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from ...compositor.graph import GraphNode
from ...compositor.nodes import NODE_KINDS, NodeKind, ParamSpec, SocketType, default_params
from ...widgets.theming import theme_color

NODE_WIDTH = 184.0
HEADER = 28.0
ROW = 25.0
PAD = 10.0
SOCKET_RADIUS = 5.0
SOCKET_ROW = 22.0
MAX_INLINE_PARAMS = 5
INPUT_WIDTH, INPUT_HEIGHT = 250.0, 82.0
VIEWER_WIDTH, VIEWER_HEIGHT = 300.0, 250.0
BROWSE_HEIGHT = 22.0
CORNER = 8.0
SLIDER_LEFT = 62.0
SLIDER_RIGHT = 52.0
VALUE_WIDTH = 46.0

#: Hue offsets applied to the theme accent, so typed sockets read apart in every theme.
SOCKET_HUES: dict[SocketType, int] = {
    SocketType.IMAGE: 0,
    SocketType.MASK: 150,
    SocketType.SCALAR: 45,
    SocketType.DEPTH: 265,
    SocketType.VECTOR: 95,
    SocketType.COLOR: 20,
}

SOCKET_TYPE_NAMES: dict[SocketType, str] = {
    SocketType.IMAGE: "Image",
    SocketType.MASK: "Mask",
    SocketType.SCALAR: "Value",
    SocketType.DEPTH: "Depth",
    SocketType.VECTOR: "Vector",
    SocketType.COLOR: "Colour",
}


def socket_colour(socket_type: SocketType) -> QColor:
    """The colour painted for `socket_type`: the theme accent, hue-shifted per type."""
    accent = theme_color("canvas_accent")
    offset = SOCKET_HUES.get(socket_type, 0)
    if not offset:
        return accent
    hue = accent.hue()
    hue = 200 if hue < 0 else hue
    saturation = max(0.35, accent.saturationF())
    value = max(0.55, accent.valueF())
    return QColor.fromHsvF(((hue + offset) % 360) / 360.0, min(1.0, saturation), value)


def socket_type_name(socket_type: SocketType) -> str:
    """The human name of a socket type (`image` → *Image*)."""
    return SOCKET_TYPE_NAMES.get(socket_type, str(socket_type))


def spec_of(node: GraphNode) -> NodeKind:
    """The node kind's declaration."""
    return NODE_KINDS.get(node.kind, NODE_KINDS["exposure"])


def visible_params(node: GraphNode) -> tuple[ParamSpec, ...]:
    """The parameters that get a row in the node frame (the rest live in the panel)."""
    return spec_of(node).params[:MAX_INLINE_PARAMS]


def hidden_param_count(node: GraphNode) -> int:
    """How many parameters are only editable in the Selected Node panel."""
    return max(0, len(spec_of(node).params) - MAX_INLINE_PARAMS)


def uses_socket_band(kind: str) -> bool:
    """Whether a node kind stacks its sockets in a band (more than one port on a side)."""
    spec = NODE_KINDS.get(kind, NODE_KINDS["exposure"])
    return len(spec.inputs) > 1 or len(spec.outputs) > 1


def kind_size(kind: str, collapsed: bool = False) -> tuple[float, float]:
    """The world-space (width, height) of a node kind's frame (collapsed: header and sockets only)."""
    spec = NODE_KINDS.get(kind, NODE_KINDS["exposure"])
    if kind == "input":
        width = INPUT_WIDTH
    elif kind == "viewer":
        width = VIEWER_WIDTH
    else:
        width = NODE_WIDTH
    if collapsed:
        slots = max(1, len(spec.inputs), len(spec.outputs))
        body = slots * SOCKET_ROW if uses_socket_band(kind) else SOCKET_ROW + 6.0
        return width, HEADER + body
    if kind == "input":
        return width, INPUT_HEIGHT
    if kind == "viewer":
        return width, VIEWER_HEIGHT
    rows = min(len(spec.params), MAX_INLINE_PARAMS) + (1 if len(spec.params) > MAX_INLINE_PARAMS else 0)
    height = HEADER + PAD + rows * ROW + PAD
    if uses_socket_band(kind):
        height += max(1, len(spec.inputs), len(spec.outputs)) * SOCKET_ROW
    return width, height


def node_size(node: GraphNode, collapsed: bool = False) -> tuple[float, float]:
    """The world-space (width, height) of a node's frame."""
    return kind_size(node.kind, collapsed)


def node_rect(node: GraphNode, collapsed: bool = False) -> QRectF:
    """The node's world-space frame."""
    width, height = node_size(node, collapsed)
    return QRectF(node.x, node.y, width, height)


def header_rect(rect: QRectF) -> QRectF:
    """The title bar of a node (always visible, even when collapsed)."""
    return QRectF(rect.left(), rect.top(), rect.width(), HEADER)


def collapse_rect(rect: QRectF) -> QRectF:
    """The collapse / expand arrow in the header's top right corner."""
    return QRectF(rect.right() - 23.0, rect.top() + 6.0, 16.0, 16.0)


def socket_band(node: GraphNode, rect: QRectF, collapsed: bool = False) -> QRectF:
    """The area the socket slots occupy (below the parameter rows when expanded)."""
    if collapsed or node.kind in ("input", "viewer") or not uses_socket_band(node.kind):
        return QRectF(rect.left(), rect.top() + HEADER, rect.width(), rect.height() - HEADER)
    rows = min(len(spec_of(node).params), MAX_INLINE_PARAMS) + (1 if hidden_param_count(node) else 0)
    top = rect.top() + HEADER + PAD + rows * ROW
    slots = max(1, len(node.inputs), len(node.outputs))
    return QRectF(rect.left(), top, rect.width(), slots * SOCKET_ROW)


def _slot_centre(band: QRectF, index: int, count: int, banded: bool) -> float:
    """The y of slot `index` of `count` inside `band` (centred when the node has no socket band)."""
    if count <= 1 or not banded:
        return band.center().y()
    return band.top() + band.height() * (index + 0.5) / count


def socket_points(node: GraphNode, rect: QRectF, collapsed: bool = False) -> dict[tuple[str, str], QPointF]:
    """Every socket centre, keyed ``("input" | "output", socket_key)``."""
    points: dict[tuple[str, str], QPointF] = {}
    band = socket_band(node, rect, collapsed)
    banded = uses_socket_band(node.kind)
    for index, spec in enumerate(node.inputs):
        points[("input", spec.key)] = QPointF(rect.left(), _slot_centre(band, index, len(node.inputs), banded))
    for index, spec in enumerate(node.outputs):
        points[("output", spec.key)] = QPointF(rect.right(), _slot_centre(band, index, len(node.outputs), banded))
    return points


def sockets(node: GraphNode, rect: QRectF, collapsed: bool = False) -> dict[str, QPointF | None]:
    """The legacy input / output socket centres (the input node has no input, the viewer no output)."""
    points = socket_points(node, rect, collapsed)
    first_in = node.inputs[0].key if node.inputs else None
    first_out = node.outputs[0].key if node.outputs else None
    return {
        "input": points.get(("input", first_in)) if first_in is not None else None,
        "output": points.get(("output", first_out)) if first_out is not None else None,
    }


def socket_point(node: GraphNode, rect: QRectF, direction: str, key: str,
                 collapsed: bool = False) -> QPointF | None:
    """The centre of one named socket (None when the node does not declare it)."""
    return socket_points(node, rect, collapsed).get((direction, key))


def socket_at(node: GraphNode, rect: QRectF, position: QPointF,
              collapsed: bool = False) -> tuple[str, str] | None:
    """The ``(direction, socket_key)`` whose centre is nearest `position`, within the socket hit area."""
    tolerance = SOCKET_HIT_RADIUS
    best: tuple[float, str, str] | None = None
    for (direction, key), centre in socket_points(node, rect, collapsed).items():
        distance = abs(centre.x() - position.x()) ** 2 + abs(centre.y() - position.y()) ** 2
        if distance <= tolerance * tolerance and (best is None or distance < best[0]):
            best = (distance, direction, key)
    return (best[1], best[2]) if best is not None else None


SOCKET_HIT_RADIUS = 9.0


def param_specs(node: GraphNode) -> tuple[ParamSpec, ...]:
    """The node kind's parameters (empty for input / viewer)."""
    return spec_of(node).params


def param_row_rect(rect: QRectF, index: int) -> QRectF:
    """The whole row of parameter `index` (label, track and value)."""
    return QRectF(rect.left() + PAD, rect.top() + HEADER + PAD + index * ROW, rect.width() - 2 * PAD, ROW)


def param_track_rect(rect: QRectF, index: int) -> QRectF:
    """The slider track of parameter `index`."""
    row = param_row_rect(rect, index)
    return QRectF(row.left() + SLIDER_LEFT, row.center().y() - 2.0,
                  max(20.0, row.width() - SLIDER_LEFT - SLIDER_RIGHT), 4.0)


def param_value_rect(rect: QRectF, index: int) -> QRectF:
    """The editable number field of parameter `index` (the right end of its row)."""
    row = param_row_rect(rect, index)
    return QRectF(row.right() - VALUE_WIDTH, row.top(), VALUE_WIDTH, row.height())


def param_at(node: GraphNode, rect: QRectF, pos: QPointF,
             collapsed: bool = False) -> tuple[ParamSpec, QRectF] | None:
    """The numeric parameter whose row contains `pos`, with its track rectangle."""
    if collapsed:
        return None
    for index, spec in enumerate(visible_params(node)):
        if spec.numeric() and param_row_rect(rect, index).contains(pos):
            return spec, param_track_rect(rect, index)
    return None


def param_value_at(node: GraphNode, rect: QRectF, pos: QPointF,
                   collapsed: bool = False) -> tuple[ParamSpec, QRectF] | None:
    """The numeric parameter whose number field contains `pos`, with that field's rectangle."""
    if collapsed:
        return None
    for index, spec in enumerate(visible_params(node)):
        if not spec.numeric():
            continue
        field = param_value_rect(rect, index)
        if field.contains(pos):
            return spec, field
    return None


def value_at_x(spec: ParamSpec, track: QRectF, x: float) -> float:
    """The parameter value under screen / world x on `track`."""
    fraction = (x - track.left()) / max(1.0, track.width())
    return spec.value_at(fraction)


def browse_rect(rect: QRectF) -> QRectF:
    """The input node's *Browse…* button."""
    return QRectF(rect.right() - PAD - 78.0, rect.bottom() - PAD - BROWSE_HEIGHT, 78.0, BROWSE_HEIGHT)


def paint_node(painter: QPainter, node: GraphNode, rect: QRectF, selected: bool, image: QImage | None,
               path: str = "", collapsed: bool = False) -> None:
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
    painter.drawText(header.adjusted(10, 0, -28, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                     node.title)
    font.setBold(False)
    painter.setFont(font)
    _paint_collapse(painter, rect, collapsed, text)

    if collapsed:
        _paint_socket_labels(painter, node, rect, text, collapsed=True)
    elif node.kind == "input":
        _paint_input(painter, rect, text, path)
    elif node.kind == "viewer":
        _paint_viewer(painter, rect, image, text, ground)
    else:
        _paint_params(painter, node, rect, text, accent, ground)
        _paint_socket_labels(painter, node, rect, text)
    if node.kind not in ("input", "viewer") and node.muted:
        overlay = theme_color("canvas_bg")
        overlay.setAlpha(165)                           # fade the whole cell toward the canvas background
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(overlay)
        painter.drawRoundedRect(rect, CORNER, CORNER)


def _paint_collapse(painter: QPainter, rect: QRectF, collapsed: bool, text: QColor) -> None:
    """The chevron in the header: down when open, right when collapsed."""
    box = collapse_rect(rect)
    centre = box.center()
    painter.setPen(QPen(text.darker(115), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if collapsed:
        path = [QPointF(centre.x() - 2.0, centre.y() - 4.0), QPointF(centre.x() + 2.0, centre.y()),
                QPointF(centre.x() - 2.0, centre.y() + 4.0)]
    else:
        path = [QPointF(centre.x() - 4.0, centre.y() - 2.0), QPointF(centre.x(), centre.y() + 2.0),
                QPointF(centre.x() + 4.0, centre.y() - 2.0)]
    painter.drawPolyline(path)


def _paint_input(painter: QPainter, rect: QRectF, text: QColor, path: str) -> None:
    painter.setPen(text)
    area = QRectF(rect.left() + PAD, rect.top() + HEADER + 6, rect.width() - 2 * PAD, 18)
    painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Source image from disk")
    button = browse_rect(rect)
    path_width = max(40.0, button.left() - 6.0 - area.left())
    shown = painter.fontMetrics().elidedText(path or "No file — use Browse…", Qt.TextElideMode.ElideMiddle,
                                              int(path_width))
    painter.setPen(text.darker(120))
    painter.drawText(QRectF(area.left(), area.bottom(), path_width, 18),
                     Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, shown)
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
    specs = visible_params(node)
    for index, spec in enumerate(specs):
        row = param_row_rect(rect, index)
        value = node.params.get(spec.name, spec.default)
        painter.setPen(text)
        label = QRectF(row.left(), row.top(), SLIDER_LEFT - 4, row.height())
        painter.drawText(label, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, spec.label)
        if not spec.numeric():
            painter.setPen(text.darker(115))
            painter.drawText(row.adjusted(SLIDER_LEFT, 0, 0, 0),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, spec.format(value))
            continue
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
        painter.drawText(param_value_rect(rect, index), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                         f"{float(value):.2f}{spec.suffix}")
    hidden = hidden_param_count(node)
    if hidden:
        row = param_row_rect(rect, len(specs))
        painter.setPen(text.darker(130))
        painter.drawText(row, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         f"+{hidden} more in the panel")


def _paint_socket_labels(painter: QPainter, node: GraphNode, rect: QRectF, text: QColor,
                         collapsed: bool = False) -> None:
    """Name the sockets when a node has more than one on a side (one is obvious)."""
    font = QFont(painter.font())
    font.setPointSizeF(max(6.0, font.pointSizeF() - 1.0))
    painter.setFont(font)
    points = socket_points(node, rect, collapsed)
    painter.setPen(text.darker(125))
    if len(node.inputs) > 1:
        for spec in node.inputs:
            centre = points[("input", spec.key)]
            box = QRectF(centre.x() + 8, centre.y() - 8, 62, 16)
            painter.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, spec.label)
    if len(node.outputs) > 1:
        for spec in node.outputs:
            centre = points[("output", spec.key)]
            box = QRectF(centre.x() - 70, centre.y() - 8, 62, 16)
            painter.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, spec.label)


def paint_socket(painter: QPainter, point: QPointF, filled: bool,
                 socket_type: SocketType = SocketType.IMAGE) -> None:
    """Draw one typed input / output socket."""
    colour = socket_colour(socket_type)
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


def default_parameter(kind: str, name: str):
    """The default of parameter `name` of `kind` (None when it does not exist)."""
    return default_params(kind).get(name)


__all__ = ["NODE_WIDTH", "HEADER", "ROW", "PAD", "SOCKET_RADIUS", "SOCKET_ROW", "MAX_INLINE_PARAMS",
           "SOCKET_HUES", "kind_size", "uses_socket_band", "node_size", "node_rect", "header_rect",
           "collapse_rect", "sockets", "socket_points", "socket_point",
           "socket_at", "socket_colour", "socket_type_name", "socket_band", "visible_params",
           "hidden_param_count", "param_specs", "param_row_rect", "param_track_rect", "param_value_rect",
           "param_at", "param_value_at", "value_at_x", "browse_rect", "paint_node", "paint_socket", "paint_link",
           "painter_path", "fit_rect", "default_parameter", "spec_of"]
