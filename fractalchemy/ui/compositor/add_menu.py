"""The compositor's searchable add-node popup (`Shift+A`, *Add ▾*, double-click, right-click).

A small frameless `Qt.Popup` with a query line and a list of the grading kinds, modelled on the
command palette (`widgets/command_palette.py`).  Matching is fuzzy (`search.fuzzy_score`): a title
match counts double, and a parameter label matches too, so "gain" finds Exposure.  The caller gives
the popup a global screen point (`open_at`); the popup only reports the chosen **kind** — where the
node belongs in the graph is the caller's business.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ...compositor.nodes import GRADING_KINDS, NodeKind
from ...search import fuzzy_score

WIDTH, HEIGHT = 300, 280


MIN_SEARCH_SCORE = 100.0


def kind_score(kind: NodeKind, query: str) -> float | None:
    """How well `query` names `kind` (a title match ranks higher; weak subsequence hits are dropped)."""
    title = fuzzy_score(query, kind.title)
    best = title
    for text in (*kind.keywords, kind.category, *(spec.label for spec in kind.params)):
        score = fuzzy_score(query, text)
        if score is not None and (best is None or score > best):
            best = score
    if best is None or best < MIN_SEARCH_SCORE:
        return None
    return best * 2 if title == best else best


def rank_kinds(kinds: tuple[NodeKind, ...], query: str) -> list[NodeKind]:
    """The kinds matching `query`, best first (empty lists them all).

    A title match counts double and a parameter label matches too, so "gain" finds Exposure; the
    fields are scored separately (not as one long string) and weak subsequence hits are dropped, so a
    three-letter query still returns the nodes it actually names rather than half the library.
    """
    if not query.strip():
        return list(kinds)
    scored = []
    for index, kind in enumerate(kinds):
        score = kind_score(kind, query)
        if score is not None:
            scored.append((score, index, kind))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [kind for _score, _index, kind in scored]


class AddNodeMenu(QDialog):
    """The popup (see the module docstring).

    Signals:
        chosen(str): A node kind was picked (its key).
    """

    chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.query = QLineEdit(self)
        self.query.setPlaceholderText("Add a node…  (↑ ↓, Enter, Esc)")
        self.query.setClearButtonEnabled(True)
        self.list = QListWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.query)
        layout.addWidget(self.list, 1)
        self.resize(WIDTH, HEIGHT)
        self.query.textChanged.connect(self.refresh)
        self.query.installEventFilter(self)
        self.list.itemClicked.connect(lambda _item: self.choose_current())
        self.refresh("")

    def open_at(self, point: QPoint) -> None:
        """Show the popup at a screen `point`, clamped to the screen under it."""
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            point = QPoint(min(max(point.x(), area.left()), area.right() - self.width() + 1),
                           min(max(point.y(), area.top()), area.bottom() - self.height() + 1))
        self.query.clear()
        self.refresh("")
        self.move(point)
        self.show()
        self.query.setFocus(Qt.FocusReason.PopupFocusReason)

    def refresh(self, query: str) -> None:
        """List the kinds matching `query`."""
        self.list.clear()
        for kind in rank_kinds(GRADING_KINDS, query):
            item = QListWidgetItem(f"{kind.title}   ·   {kind.category}")
            item.setData(Qt.ItemDataRole.UserRole, kind.key)
            labels = ", ".join(spec.label for spec in kind.params)
            if labels:
                item.setToolTip(f"Parameters: {labels}")
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def kinds(self) -> list[str]:
        """The listed kinds, in order (tests)."""
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def choose_current(self) -> bool:
        """Pick the highlighted kind; returns whether there was one."""
        item = self.list.currentItem()
        if item is None:
            return False
        self.choose(str(item.data(Qt.ItemDataRole.UserRole)))
        return True

    def choose(self, kind: str) -> None:
        """Accept with `kind` and close."""
        self.accept()
        self.chosen.emit(kind)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override: the query line's keys
        if watched is self.query and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                row = self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                if 0 <= row < self.list.count():
                    self.list.setCurrentRow(row)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.choose_current()
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(watched, event)


__all__ = ["AddNodeMenu", "rank_kinds", "kind_score", "MIN_SEARCH_SCORE"]
