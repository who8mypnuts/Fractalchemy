"""The compositor's searchable add-node popup (`Shift+A`, *Add ▾*, double-click, right-click).

A small frameless `Qt.Popup` with a query line and a list of the grading kinds, modelled on the
command palette (`widgets/command_palette.py`).  With no query the kinds are **grouped under their
category**, in a Blender-style order (Source, Colour, Filter, Transform, Channels, Mask, Composite,
Utility) and alphabetical within a group, so related nodes sit together.  Typing switches to one
ranked list: matching is fuzzy (`search.fuzzy_score`), a title match counts double, and a parameter
label matches too, so "gain" finds Exposure.  The caller gives the popup a global screen point
(`open_at`); the popup only reports the chosen **kind** — where the node belongs in the graph is the
caller's business.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ...compositor.nodes import GRADING_KINDS, NodeKind
from ...search import fuzzy_score
from ...widgets.theming import theme_color

WIDTH, HEIGHT = 300, 280


MIN_SEARCH_SCORE = 100.0

# The order the categories are listed in when the popup is empty (Blender lists Input, Color, Filter, … in a
# deliberate order rather than alphabetically).  A category that is not named here follows, alphabetically, so a
# new group added to `nodes.py` still appears without touching this module.
CATEGORY_ORDER = ("Source", "Colour", "Filter", "Transform", "Channels", "Mask", "Composite", "Utility")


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


def category_rank(category: str) -> tuple[int, str]:
    """Sort key placing the named categories in `CATEGORY_ORDER`, then anything else alphabetically."""
    try:
        return CATEGORY_ORDER.index(category), ""
    except ValueError:
        return len(CATEGORY_ORDER), category.casefold()


def grouped_kinds(kinds: tuple[NodeKind, ...] = GRADING_KINDS) -> list[tuple[str, list[NodeKind]]]:
    """`kinds` split by category, groups in `CATEGORY_ORDER` and each group sorted by title."""
    groups: dict[str, list[NodeKind]] = {}
    for kind in kinds:
        groups.setdefault(kind.category, []).append(kind)
    return [(category, sorted(groups[category], key=lambda kind: kind.title.casefold()))
            for category in sorted(groups, key=category_rank)]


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
        self.list.itemClicked.connect(self._item_clicked)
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
        """List the kinds matching `query`: grouped by category when empty, one ranked list when typing."""
        self.list.clear()
        query = query.strip()
        if query:
            for kind in rank_kinds(GRADING_KINDS, query):
                self._add_kind(kind, show_category=True)
        else:
            for category, kinds in grouped_kinds():
                self._add_header(category)
                for kind in kinds:
                    self._add_kind(kind, show_category=False)
        self._select_first_kind()

    def _add_kind(self, kind: NodeKind, show_category: bool) -> None:
        text = f"{kind.title}   ·   {kind.category}" if show_category else kind.title
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, kind.key)
        labels = ", ".join(spec.label for spec in kind.params)
        if labels:
            item.setToolTip(f"Parameters: {labels}")
        self.list.addItem(item)

    def _add_header(self, category: str) -> None:
        """A non-selectable section title (the keyboard and Enter skip it)."""
        item = QListWidgetItem(category.upper())
        item.setFlags(Qt.ItemFlag.NoItemFlags)          # cannot be clicked, current or chosen
        font = item.font()
        font.setBold(True)
        font.setPointSizeF(max(7.0, font.pointSizeF() - 0.5))
        item.setFont(font)
        item.setForeground(theme_color("dim_text"))
        item.setToolTip(f"{category} nodes")
        self.list.addItem(item)

    def _select_first_kind(self) -> None:
        for row in range(self.list.count()):
            if self.list.item(row).flags() & Qt.ItemFlag.ItemIsSelectable:
                self.list.setCurrentRow(row)
                return

    def _item_clicked(self, item: QListWidgetItem) -> None:
        if item.flags() & Qt.ItemFlag.ItemIsSelectable:
            self.choose_current()

    def kinds(self) -> list[str]:
        """The listed kinds, in order, without the category headers (tests)."""
        return [item.data(Qt.ItemDataRole.UserRole) for item in self._items() if self._is_kind(item)]

    def sections(self) -> list[tuple[str, list[str]]]:
        """The visible grouping, ``[("SOURCE", ["color", …]), …]`` (tests)."""
        sections: list[tuple[str, list[str]]] = []
        current: list[str] | None = None
        for row in range(self.list.count()):
            item = self.list.item(row)
            if self._is_kind(item):
                if current is None:
                    current = []
                    sections.append(("", current))
                current.append(str(item.data(Qt.ItemDataRole.UserRole)))
            else:
                current = []
                sections.append((item.text(), current))
        return sections

    def _items(self) -> list[QListWidgetItem]:
        return [self.list.item(row) for row in range(self.list.count())]

    @staticmethod
    def _is_kind(item: QListWidgetItem) -> bool:
        return bool(item.flags() & Qt.ItemFlag.ItemIsSelectable)

    def choose_current(self) -> bool:
        """Pick the highlighted kind; returns whether there was one."""
        item = self.list.currentItem()
        if item is None or not self._is_kind(item):
            return False
        self.choose(str(item.data(Qt.ItemDataRole.UserRole)))
        return True

    def _move_current(self, step: int) -> None:
        """Move the highlight by `step` rows, skipping the headers (and stopping at either end)."""
        row = self.list.currentRow()
        row = (0 if step > 0 else self.list.count() - 1) if row < 0 else row + step
        while 0 <= row < self.list.count():
            if self._is_kind(self.list.item(row)):
                self.list.setCurrentRow(row)
                return
            row += step

    def choose(self, kind: str) -> None:
        """Accept with `kind` and close."""
        self.accept()
        self.chosen.emit(kind)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override: the query line's keys
        if watched is self.query and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self._move_current(-1 if key == Qt.Key.Key_Up else 1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.choose_current()
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(watched, event)


__all__ = ["AddNodeMenu", "CATEGORY_ORDER", "category_rank", "grouped_kinds", "rank_kinds", "kind_score",
           "MIN_SEARCH_SCORE"]
