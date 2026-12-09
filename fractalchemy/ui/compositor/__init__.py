"""The compositor's Qt window, canvas, node painting, facts panel and save dialog."""

from .canvas import GraphCanvas
from .panel import FactsPanel
from .window import WINDOW_TITLE, CompositorWindow

__all__ = ["CompositorWindow", "WINDOW_TITLE", "GraphCanvas", "FactsPanel"]
