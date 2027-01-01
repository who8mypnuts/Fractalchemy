import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fractalchemy import config  # noqa: E402

config.PREVIEW_REFINE_TO = 0.0   # windows built by the tests stop at their configured passes (render tests opt in)

from fractalchemy.machines import set_strict  # noqa: E402

set_strict(True)                 # an illegal state-machine event fails the test that caused it (the app logs and refuses)

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
NOT_SAMPLES = ("aposource", "apophysis-7x", "fragmentarium")  # reference source code kept under samples/, not gradient files


@pytest.fixture(autouse=True)
def _no_unsaved_fractal_prompt(request, monkeypatch, tmp_path_factory):
    """Closing a main window with unsaved fractal edits asks Save / Discard / Cancel (a modal box that would stall an
    offscreen test); tests answer "discard" unless they are marked `quit_prompt` to exercise the real question. Every
    test also gets its own crash-recovery folder, so one test's windows never leave "crashed sessions" for the next."""
    monkeypatch.setattr(config, "RECOVERY_DIR", tmp_path_factory.mktemp("recovery"))
    if request.node.get_closest_marker("quit_prompt") is None:
        from fractalchemy.ui.fractal_file_actions import FractalFileActions
        monkeypatch.setattr(FractalFileActions, "confirm_discard", lambda self: True)


@pytest.fixture(scope="session")
def samples() -> Path:
    return SAMPLES


def sample_files(root: Path) -> list[Path]:
    """Every gradient-bearing sample file under `root`, skipping the reference source trees."""
    return [p for p in root.rglob("*") if p.is_file() and not set(p.relative_to(root).parts) & set(NOT_SAMPLES)]


def copy_samples(root: Path, destination: Path) -> Path:
    """Copy the sample files (not the reference source trees) to `destination`."""
    import shutil

    shutil.copytree(root, destination, ignore=shutil.ignore_patterns(*NOT_SAMPLES))
    return destination


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def test_transform():
    """A test-only display transform registered under the public registry seam and removed afterwards."""
    import numpy as np

    from fractalchemy.compositor.colour import register_display_transform, unregister_display_transform

    def invert(linear: np.ndarray) -> np.ndarray:
        linear = np.asarray(linear, dtype=np.float32)
        out = np.empty(linear.shape, dtype=np.float32)
        out[..., :3] = 1.0 - np.clip(linear[..., :3], 0.0, 1.0)
        if linear.shape[-1] > 3:
            out[..., 3] = np.clip(linear[..., 3], 0.0, 1.0)
        return out

    transform_id = "test-invert"
    register_display_transform(transform_id, "Test Invert", invert)
    try:
        yield transform_id
    finally:
        unregister_display_transform(transform_id)


@pytest.fixture(autouse=True)
def _reset_keyboard_modifiers():
    """Synthetic key events sent with `QApplication.sendEvent` leave their modifiers in `QApplication.keyboardModifiers()`
    (the window system never released them); tests that read the modifiers later (Apophysis's Shift / Ctrl step factors)
    would see a phantom Shift. A simulated release through QTest clears the state after every test."""
    yield
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is not None and app.keyboardModifiers() != Qt.KeyboardModifier.NoModifier:
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QWidget
        QTest.keyRelease(QWidget(), Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)


def spin(ms: int = 400) -> None:
    """Run the Qt event loop for a while so queued signals / background results arrive."""
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_until(predicate, timeout_ms: int = 5000) -> None:
    """Poll until `predicate()` is truthy; exceptions (e.g. reading a file mid-write) count as 'not yet'."""
    for _ in range(timeout_ms // 50):
        try:
            if predicate():
                return
        except Exception:  # noqa: BLE001
            pass
        spin(50)
    raise AssertionError("timed out waiting for condition")


@pytest.fixture(scope="session")
def _shared_gl_context():
    from fractalchemy.render.gpu_engine import create_context

    ctx = create_context()
    yield ctx
    ctx.release()


@pytest.fixture
def gl_context(_shared_gl_context):
    """A standalone OpenGL context, made current for the test (other tests' GpuEngines have their own)."""
    with _shared_gl_context:
        yield _shared_gl_context


# --- main-window helpers shared by the UI test modules ---------------------------------------
@pytest.fixture
def main_window_factory(qapp, tmp_path):
    """Builds MainWindows on the CPU engine with private settings, and closes them without prompts."""
    from PySide6.QtCore import QSettings

    from fractalchemy.library.catalog import FRACTAL_CATALOG
    from fractalchemy.library.roots import LibraryRoots
    from fractalchemy.ui.main_window import MainWindow

    windows = []

    def make(fractal_root: Path | None = None, size: tuple[int, int] = (640, 420), cheap_renders: bool = False):
        settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
        roots = LibraryRoots(settings, key=FRACTAL_CATALOG.roots_key)
        if fractal_root is not None:
            roots.add(fractal_root)
        win = MainWindow(LibraryRoots(settings), roots, prefer_gpu=False, settings=settings)
        win.resize(*size)
        win.show()
        if cheap_renders:
            win.inspectorPanel.set_values(1, 1.0)
        if fractal_root is not None:
            wait_until(lambda: win.fractalLibraryPanel.model.rowCount() == 1 and not win.fractal_library._pending)
        windows.append(win)
        return win

    yield make
    for win in windows:
        win.gradient_library.document.modified = False
        win.animation.document.mark_saved()
        win.close()


def open_flame_and_wait(win, path: Path, index: int = 0, announce: bool = False, gradient_too: bool = False) -> None:
    """Open flame `index` of `path` in a MainWindow and wait until the document (and optionally the gradient editor) shows it."""
    win.open_path(path, index)
    wait_until(lambda: win.document.is_showing(path, index)
               and (not gradient_too or win.gradient_library.document.is_showing(path, index)))


def wait_for_render(win, timeout_ms: int = 60000) -> None:
    """Wait until the viewport has a finished render of what it currently shows."""
    wait_until(lambda: win.viewport.stats is not None and win.viewport.stats.finished
               and win.viewport.stats.width == win.viewport.image_rect.width(), timeout_ms=timeout_ms)


# --- synthetic mouse input for widget tests -------------------------------------------------------------------
def mouse_press(widget, pos, button=None, modifiers=None) -> None:
    """Send a mouse-press event to `widget` at `pos` (widget coordinates)."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    button = Qt.MouseButton.LeftButton if button is None else button
    modifiers = Qt.KeyboardModifier.NoModifier if modifiers is None else modifiers
    QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseButtonPress, pos, widget.mapToGlobal(pos.toPoint()), button, button, modifiers))


def mouse_move(widget, pos, button=None, modifiers=None) -> None:
    """Send a mouse-move event (with `button` held; None = no button, a hover)."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    held = Qt.MouseButton.NoButton if button is None else button
    modifiers = Qt.KeyboardModifier.NoModifier if modifiers is None else modifiers
    QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, pos, widget.mapToGlobal(pos.toPoint()), Qt.MouseButton.NoButton,
                                               held, modifiers))


def mouse_release(widget, pos, button=None, modifiers=None) -> None:
    """Send a mouse-release event."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    button = Qt.MouseButton.LeftButton if button is None else button
    modifiers = Qt.KeyboardModifier.NoModifier if modifiers is None else modifiers
    QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseButtonRelease, pos, widget.mapToGlobal(pos.toPoint()), button,
                                               Qt.MouseButton.NoButton, modifiers))


def mouse_drag(widget, start, end, modifiers=None, steps: int = 4) -> None:
    """Press at `start`, move to `end` in `steps`, release (left button)."""
    from PySide6.QtCore import Qt

    button = Qt.MouseButton.LeftButton
    mouse_press(widget, start, button, modifiers)
    for i in range(1, steps + 1):
        mouse_move(widget, start + (end - start) * (i / steps), button, modifiers)
    mouse_release(widget, end, button, modifiers)


# --- compositor window lifecycle helpers (WP5-5) -----------------------------------------------------------------
def assert_compositor_clean(window) -> None:
    """Raise `AssertionError` when a compositor window still owns a timer, worker thread or pending job."""
    from PySide6.QtCore import QThread, QThreadPool

    offending = []
    if window._timer.isActive():
        offending.append("debounce timer is active")
    if window._worker_pool is QThreadPool.globalInstance():
        offending.append("worker pool is the global QThreadPool")
    if window._worker_pool.activeThreadCount() != 0:
        offending.append("worker pool has an active thread")
    for thread in window.findChildren(QThread):
        if thread.isRunning():
            offending.append(f"child QThread {thread} is running")
    if offending:
        raise AssertionError("compositor window is not clean: " + "; ".join(offending))


class CompositorLeakGuard:
    """Track compositor windows and assert none leaves timers or worker threads behind."""

    def __init__(self):
        self.windows = []

    def register(self, window) -> None:
        self.windows.append(window)

    def assert_clean(self, window) -> None:
        assert_compositor_clean(window)

    def assert_all_clean(self) -> None:
        from shiboken6 import isValid

        for window in self.windows:
            if isValid(window):
                self.assert_clean(window)


@pytest.fixture
def compositor_leak_guard(qapp):
    """Yield a leak guard and close/assert every compositor window registered with it."""
    from shiboken6 import isValid

    guard = CompositorLeakGuard()
    yield guard
    for window in guard.windows:
        if not isValid(window):
            continue
        window.hide()
        window.close()
    guard.assert_all_clean()


@pytest.fixture
def compositor_window(qapp, tmp_path, compositor_leak_guard):
    """A visible compositor window with private settings, registered with the leak guard."""
    from PySide6.QtCore import QSettings

    from fractalchemy.ui.compositor import CompositorWindow

    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    window = CompositorWindow(settings=settings)
    window.show()
    qapp.processEvents()
    compositor_leak_guard.register(window)
    yield window, settings
    window.hide()
    window.close()
    compositor_leak_guard.assert_clean(window)
