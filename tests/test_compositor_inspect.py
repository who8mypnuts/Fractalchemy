"""WP7 inspect-viewer tests: the display-transform selector wiring (WP7-1) and the inspect widget (WP7-2)."""

import numpy as np
import pytest
from PySide6.QtCore import QPointF, QRectF, QSettings
from PySide6.QtGui import QColor

from fractalchemy.compositor.colour import (apply_display_transform, display_transform_ids, display_transform_label,
                                            to_display_rgba8, to_display_uint16)
from fractalchemy.compositor.io import (DISPLAY_TRANSFORM_KEY, GRAPHS_KEY, PRESETS_KEY, load_display_transform,
                                        save_display_transform)
from fractalchemy.render.output import SaveOptions, format_for_path
from fractalchemy.solid.hdri import read_exr_planes
from fractalchemy.ui.compositor import CompositorWindow
from fractalchemy.ui.compositor.inspect import CHECKER_DARK, CHECKER_LIGHT, CHECKER_SIZE, InspectViewer
from fractalchemy.widgets.images import rgba_to_qimage
from tests.conftest import mouse_move, wait_until
from tests.test_compositor_window import _png8, _qimage_rgba
from tests.test_final_render import _read_png16 as read_png16


def _open(settings: QSettings, leak_guard) -> CompositorWindow:
    """Show a window for `settings` and register it with the leak guard."""
    window = CompositorWindow(settings=settings)
    window.show()
    leak_guard.register(window)
    return window


def test_display_transform_selector_populated_from_registry_and_reflects_setting(qapp, tmp_path,
                                                                                 compositor_leak_guard,
                                                                                 test_transform):
    """The combo mirrors the registry: built-ins only by default, every registered entry, and the saved choice."""
    from fractalchemy.compositor.colour import (_DISPLAY_TRANSFORMS, register_display_transform,
                                                unregister_display_transform)

    # the shipped registry contains sRGB only: a default window exposes exactly that one entry
    label, fn = _DISPLAY_TRANSFORMS[test_transform]
    unregister_display_transform(test_transform)
    default = _open(QSettings(str(tmp_path / "default.ini"), QSettings.Format.IniFormat), compositor_leak_guard)
    combo = default.display_transform_combo
    assert combo.objectName() == "display_transform_combo" and combo.isVisible()
    assert combo.count() == 1
    assert combo.itemText(0) == "Standard sRGB" and combo.itemData(0) == "srgb"
    assert combo.currentIndex() == 0 and default.display_transform == "srgb"
    register_display_transform(test_transform, label, fn)

    # registered through the public seam (the test_transform fixture) before window creation …
    ids = display_transform_ids()
    assert ids == ["srgb", test_transform]
    registered = _open(QSettings(str(tmp_path / "registered.ini"), QSettings.Format.IniFormat),
                       compositor_leak_guard)
    combo = registered.display_transform_combo
    assert [combo.itemData(i) for i in range(combo.count())] == ids
    assert [combo.itemText(i) for i in range(combo.count())] == [display_transform_label(i) for i in ids]

    # … and a choice saved through the shared helper loads into the combo
    seeded = QSettings(str(tmp_path / "seeded.ini"), QSettings.Format.IniFormat)
    save_display_transform(seeded, test_transform)
    seeded_window = _open(seeded, compositor_leak_guard)
    assert seeded_window.display_transform == test_transform
    assert seeded_window.display_transform_combo.currentData() == test_transform


def test_selector_change_updates_canvas_preview_and_ldr_save_without_evaluation(test_transform, compositor_window,
                                                                                tmp_path, qapp):
    """Changing the selector re-converts previews and display-referred saves from the stored raw arrays only."""
    window, _settings = compositor_window
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert window.wait_for_evaluation(5.0)
    raw = window.composite.copy()
    raw_composites = {viewer_id: image.copy() for viewer_id, image in window._composites.items()}
    calls = []
    real_runner = window._job_runner

    def counting_runner(*args, **kwargs):
        calls.append((args, kwargs))
        return real_runner(*args, **kwargs)

    window._job_runner = counting_runner
    generation = window._evaluation_generation
    combo = window.display_transform_combo
    assert combo.findData(test_transform) >= 0 and not window._timer.isActive()

    combo.setCurrentIndex(combo.findData(test_transform))
    qapp.processEvents()

    assert window.display_transform == test_transform
    assert calls == [] and window._evaluation_generation == generation and not window._timer.isActive()
    viewer = window.document.graph.viewer_node()
    shown = _qimage_rgba(window.canvas.viewer_image(viewer.id))
    np.testing.assert_array_equal(shown, _qimage_rgba(rgba_to_qimage(to_display_rgba8(raw, test_transform))))
    assert not np.array_equal(shown, _qimage_rgba(rgba_to_qimage(to_display_rgba8(raw, "srgb"))))
    np.testing.assert_array_equal(window.composite, raw)
    for viewer_id, image in window._composites.items():
        np.testing.assert_array_equal(image, raw_composites[viewer_id])

    # even a raising job runner is never invoked on a transform change
    boom_calls = []

    def boom(*args, **kwargs):
        boom_calls.append(True)
        raise AssertionError("a transform change must not evaluate")

    window._job_runner = boom
    combo.setCurrentIndex(combo.findData("srgb"))
    combo.setCurrentIndex(combo.findData(test_transform))
    qapp.processEvents()
    assert boom_calls == [] and window._evaluation_generation == generation

    # LDR saves convert through the selected transform …
    target = tmp_path / "out.png"
    window._write(target, format_for_path("out.png"), SaveOptions(depth=16, transparent=True))
    np.testing.assert_allclose(read_png16(target), to_display_uint16(raw, test_transform), atol=1)
    # … while EXR stays scene-linear and identical under both transforms
    window._write(tmp_path / "under-invert.exr", format_for_path("under-invert.exr"), SaveOptions())
    window.set_display_transform("srgb")
    window._write(tmp_path / "under-srgb.exr", format_for_path("under-srgb.exr"), SaveOptions())
    invert_planes = read_exr_planes(tmp_path / "under-invert.exr")
    srgb_planes = read_exr_planes(tmp_path / "under-srgb.exr")
    assert set(invert_planes) == set(srgb_planes)
    for channel in invert_planes:
        np.testing.assert_allclose(invert_planes[channel], srgb_planes[channel], rtol=1e-6, atol=1e-6)


def test_transform_selection_persists_and_unknown_falls_back(qapp, tmp_path, compositor_leak_guard, test_transform):
    """The choice round-trips through settings; unknown stored ids fall back to sRGB everywhere."""
    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    window = _open(settings, compositor_leak_guard)
    window.set_display_transform(test_transform)
    window.save_state()
    settings.sync()
    fresh = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    assert fresh.value(DISPLAY_TRANSFORM_KEY) == test_transform
    assert load_display_transform(fresh) == test_transform
    window.hide()
    window.close()

    reopened = _open(fresh, compositor_leak_guard)
    assert reopened.display_transform == test_transform
    assert reopened.display_transform_combo.currentData() == test_transform
    reopened.hide()
    reopened.close()

    # an unknown stored id falls back to sRGB without raising, and LDR output follows sRGB
    fresh.setValue(DISPLAY_TRANSFORM_KEY, "bogus")
    fresh.sync()
    third = _open(fresh, compositor_leak_guard)
    assert third.display_transform == "srgb"
    assert third.display_transform_combo.currentData() == "srgb"
    third.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert third.wait_for_evaluation(5.0)
    target = tmp_path / "ldr.png"
    third._write(target, format_for_path("ldr.png"), SaveOptions(depth=16, transparent=True))
    np.testing.assert_allclose(read_png16(target), to_display_uint16(third.composite, "srgb"), atol=1)

    # saving sRGB round-trips
    third.set_display_transform("srgb")
    third.save_state()
    fresh.sync()
    final = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    assert load_display_transform(final) == "srgb"


def test_async_result_applied_with_current_transform(test_transform, compositor_window, tmp_path, qapp):
    """A result that lands while a transform is selected is displayed through that transform, once."""
    from tests.test_compositor_async import _WP5BlockingRunner

    window, _settings = compositor_window
    state = _WP5BlockingRunner()
    window._job_runner = state.runner
    window.open_with_path(_png8(tmp_path / "async.png", (128, 128, 128, 255)))
    wait_until(lambda: bool(state.started))
    generation = window._evaluation_generation

    window.set_display_transform(test_transform)          # selected while the job is still pending
    state.releases[0].set()
    assert window.wait_for_evaluation(5.0)

    result_raw = np.full((2, 2, 4), 0.0, dtype=np.float32)          # the marker result of the fake runner
    viewer = window.document.graph.viewer_node()
    expected = rgba_to_qimage(to_display_rgba8(result_raw, test_transform))
    np.testing.assert_array_equal(_qimage_rgba(window.canvas.viewer_image(viewer.id)), _qimage_rgba(expected))
    np.testing.assert_array_equal(window.composite, result_raw)
    assert len(state.calls) == 1
    assert window._evaluation_generation == generation
    assert not window._timer.isActive()


def test_transform_change_does_not_alter_graph_undo_or_graph_settings(test_transform, compositor_window, tmp_path,
                                                                      qapp):
    """Transform changes touch neither the graph, its undo stack, nor the stored graph/preset keys."""
    window, settings = compositor_window
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert window.wait_for_evaluation(5.0)
    exposure = window.document.add_node("exposure", 160, 80, {"gain": 2.5})
    graph = window.document.graph
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    assert window.wait_for_evaluation(5.0)
    assert window.document.can_undo
    window.save_state()
    settings.sync()

    graph_before = window.document.graph.to_dict()
    undo_before = (window.document.can_undo, window.document.can_redo)
    graphs_before = settings.value(GRAPHS_KEY)
    presets_before = settings.value(PRESETS_KEY)
    generation = window._evaluation_generation

    combo = window.display_transform_combo
    combo.setCurrentIndex(combo.findData(test_transform))
    qapp.processEvents()
    combo.setCurrentIndex(combo.findData("srgb"))
    qapp.processEvents()

    assert window.document.graph.to_dict() == graph_before
    assert (window.document.can_undo, window.document.can_redo) == undo_before
    assert settings.value(GRAPHS_KEY) == graphs_before
    assert settings.value(PRESETS_KEY) == presets_before
    assert window._evaluation_generation == generation
    assert not window._timer.isActive()


# --- WP7-2: the inspect viewer widget -------------------------------------------------------------------------------
def test_fit_and_100_percent_geometry_mapping_and_pan(qapp):
    """Fit/100% rects, pixel-centre mapping and pan follow the pinned formulas in logical coordinates."""
    viewer = InspectViewer()
    viewer.resize(200, 120)
    viewer.set_images(output=np.zeros((4, 4, 4), dtype=np.float32))

    assert viewer.image_rect("B") == QRectF(40, 0, 120, 120)
    assert viewer.image_to_widget("B", 0, 0) == QPointF(55, 15)
    assert viewer.widget_to_image("B", QPointF(54.9, 15)) == (0, 0)
    assert viewer.widget_to_image("B", QPointF(100, 60)) == (2, 2)
    assert viewer.widget_to_image("B", QPointF(159.9, 119.9)) == (3, 3)
    assert viewer.widget_to_image("B", QPointF(39, 10)) is None
    assert viewer.widget_to_image("B", QPointF(160, 10)) is None

    viewer.resize(100, 200)
    assert viewer.image_rect("B") == QRectF(0, 50, 100, 100)
    assert viewer.image_to_widget("B", 0, 0) == QPointF(12.5, 62.5)

    viewer.set_zoom_mode("100%")
    assert viewer.image_rect("B") == QRectF(0, 0, 4, 4)
    assert viewer.image_to_widget("B", 0, 0) == QPointF(0.5, 0.5)
    assert viewer.widget_to_image("B", QPointF(3.9, 3.9)) == (3, 3)
    assert viewer.widget_to_image("B", QPointF(4.0, 0)) is None

    viewer.set_pan(10, -5)
    assert viewer.image_rect("B") == QRectF(10, -5, 4, 4)
    assert viewer.widget_to_image("B", QPointF(10.5, -4.5)) == (0, 0)
    viewer.pan(3, 4)
    assert viewer.image_rect("B") == QRectF(13, -1, 4, 4)
    viewer.set_pan(0, 0)
    assert viewer.image_rect("B") == QRectF(0, 0, 4, 4)

    with pytest.raises(ValueError):
        viewer.set_zoom_mode("200%")


def test_channel_modes_and_luma_pixels(qapp):
    """RGB matches to_display_rgba8; single channels are opaque grays; Luma is Rec.709 of the raw linear RGB."""
    viewer = InspectViewer()
    viewer.resize(64, 64)
    viewer.show()
    raw = np.zeros((2, 2, 4), dtype=np.float32)
    raw[0, 0] = (0.25, 0.5, 1.0, 0.5)
    raw[0, 1] = (2.0, 0.0, 0.0, 1.0)                       # HDR red
    raw[1, 0] = (0.0, 0.0, 0.0, 0.0)                       # transparent black
    raw[1, 1] = (1.0, 1.0, 1.0, 1.0)
    viewer.set_images(output=raw)
    expected = to_display_rgba8(raw, "srgb")

    viewer.set_channel("RGB")
    np.testing.assert_array_equal(_qimage_rgba(viewer.display_qimage("B")), expected)

    for index, mode in ((0, "R"), (1, "G"), (2, "B")):
        viewer.set_channel(mode)
        got = _qimage_rgba(viewer.display_qimage("B"))
        expected_gray = np.repeat(expected[..., index][..., None], 4, axis=2)
        expected_gray[..., 3] = 255
        np.testing.assert_array_equal(got, expected_gray)

    viewer.set_channel("A")
    got = _qimage_rgba(viewer.display_qimage("B"))
    expected_alpha = np.repeat(expected[..., 3][..., None], 4, axis=2)
    expected_alpha[..., 3] = 255
    np.testing.assert_array_equal(got, expected_alpha)

    viewer.set_channel("Luma")
    got = _qimage_rgba(viewer.display_qimage("B"))
    luma = 0.2126 * raw[..., 0] + 0.7152 * raw[..., 1] + 0.0722 * raw[..., 2]
    grey = np.stack((luma, luma, luma, np.ones_like(luma)), axis=-1)
    display_grey = apply_display_transform(grey, "srgb")[..., 0]
    np.testing.assert_allclose(got[..., 0].astype(float), display_grey * 255.0, atol=1)
    np.testing.assert_array_equal(got[..., 1], got[..., 0])
    np.testing.assert_array_equal(got[..., 2], got[..., 0])
    assert np.all(got[..., 3] == 255)
    # not Rec.709 of the display RGB (the HDR-red pixel tells the two apart)
    display = expected.astype(float)
    wrong = 0.2126 * display[..., 0] + 0.7152 * display[..., 1] + 0.0722 * display[..., 2]
    assert not np.allclose(got[..., 0].astype(float), wrong, atol=1)

    viewer.set_channel("R")                                # HDR clips only at display quantisation
    assert _qimage_rgba(viewer.display_qimage("B"))[0, 1, 0] == 255

    with pytest.raises(ValueError):
        viewer.set_channel("IR")


def test_ab_switching_uses_independent_sizes_without_evaluation(qapp):
    """A and B keep independent raw arrays, sizes and fit rects; switching changes only the active side."""
    viewer = InspectViewer()
    viewer.resize(200, 120)
    viewer.show()
    red = np.full((2, 3, 4), (1.0, 0.0, 0.0, 1.0), dtype=np.float32)
    blue = np.full((5, 4, 4), (0.0, 0.0, 1.0, 1.0), dtype=np.float32)
    viewer.set_images(source=red, output=blue)

    assert viewer.active_side == "B"
    image_a = viewer.display_qimage("A")
    assert (image_a.width(), image_a.height()) == (3, 2)
    colour = image_a.pixelColor(0, 0)
    assert (colour.red(), colour.green(), colour.blue()) == (255, 0, 0)
    image_b = viewer.display_qimage("B")
    assert (image_b.width(), image_b.height()) == (4, 5)
    colour = image_b.pixelColor(0, 0)
    assert (colour.red(), colour.green(), colour.blue()) == (0, 0, 255)

    rect_a = viewer.image_rect("A")
    rect_b = viewer.image_rect("B")
    assert rect_a.width() / rect_a.height() == pytest.approx(3 / 2)
    assert rect_b.width() / rect_b.height() == pytest.approx(4 / 5)
    assert rect_a != rect_b

    viewer.set_ab("A")
    assert viewer.active_side == "A"
    viewer.set_ab("B")
    assert viewer.active_side == "B"
    with pytest.raises(ValueError):
        viewer.set_ab("C")

    # the two sides convert independently; channel switches reuse both caches
    assert viewer.conversion_count == 2
    viewer.set_channel("Luma")
    viewer.display_qimage("A")
    viewer.display_qimage("B")
    viewer.set_channel("RGB")
    assert viewer.conversion_count == 2


def test_checkerboard_behind_alpha_and_theme_repaint(qapp):
    """The fixed checker shows through alpha, opaque output covers it, and theme changes never alter it."""
    from fractalchemy.themes import catalog
    from fractalchemy.widgets.theming import on_theme_changed, theme_manager

    viewer = InspectViewer()
    viewer.resize(64, 64)
    viewer.show()
    qapp.processEvents()

    # alpha 0: the widget is pure checker at the expected parity
    viewer.set_images(output=np.zeros((2, 2, 4), dtype=np.float32))
    image = viewer.grab().toImage()
    assert image.pixelColor(8, 8) == QColor(*CHECKER_LIGHT)
    assert image.pixelColor(CHECKER_SIZE + 8, 8) == QColor(*CHECKER_DARK)
    assert image.pixelColor(8, CHECKER_SIZE + 8) == QColor(*CHECKER_DARK)
    assert image.pixelColor(CHECKER_SIZE + 8, CHECKER_SIZE + 8) == QColor(*CHECKER_LIGHT)

    # opaque mid-grey covers the checker with the display colour
    grey = np.full((2, 2, 4), (0.5, 0.5, 0.5, 1.0), dtype=np.float32)
    viewer.set_images(output=grey)
    display8 = to_display_rgba8(grey, "srgb")[0, 0, :3].astype(int)
    image = viewer.grab().toImage()
    for point in ((8, 8), (CHECKER_SIZE + 8, 8), (8, CHECKER_SIZE + 8), (56, 56)):
        colour = image.pixelColor(*point)
        assert abs(colour.red() - display8[0]) <= 2
        assert abs(colour.green() - display8[1]) <= 2
        assert abs(colour.blue() - display8[2]) <= 2

    # alpha 0.5 composites display RGB and checker per parity
    half = np.full((2, 2, 4), (0.5, 0.5, 0.5, 0.5), dtype=np.float32)
    viewer.set_images(output=half)
    rgba = to_display_rgba8(half, "srgb")[0, 0].astype(float)
    alpha = rgba[3] / 255.0
    image = viewer.grab().toImage()
    for point, checker in (((8, 8), CHECKER_LIGHT), ((CHECKER_SIZE + 8, 8), CHECKER_DARK)):
        colour = image.pixelColor(*point)
        for channel, actual in ((0, colour.red()), (1, colour.green()), (2, colour.blue())):
            expected = round(rgba[channel] * alpha + checker[channel] * (1 - alpha))
            assert abs(actual - expected) <= 3

    # a theme change repaints without reconverting and without touching the checker constants
    viewer.set_images(output=np.zeros((2, 2, 4), dtype=np.float32))
    viewer.grab()
    count = viewer.conversion_count
    original = theme_manager().name
    other = next(name for name in catalog.THEMES if name != original)
    on_theme_changed(viewer, lambda _theme: viewer.update())
    try:
        theme_manager().apply(other, persist=False)
        qapp.processEvents()
        assert viewer.conversion_count == count
        image = viewer.grab().toImage()
        assert image.pixelColor(8, 8) == QColor(*CHECKER_LIGHT)
        assert image.pixelColor(CHECKER_SIZE + 8, 8) == QColor(*CHECKER_DARK)
    finally:
        theme_manager().apply(original, persist=False)
        qapp.processEvents()


def test_conversion_cache_reuse_and_invalidation(qapp, test_transform):
    """One conversion per (side, array identity, transform); reuse is free; None clears a side's entries."""
    viewer = InspectViewer()
    viewer.resize(64, 64)
    viewer.show()
    raw = np.full((2, 2, 4), (0.25, 0.5, 1.0, 1.0), dtype=np.float32)
    assert viewer.conversion_count == 0
    viewer.set_images(output=raw)

    viewer.display_qimage("B")
    assert viewer.conversion_count == 1
    for _ in range(3):
        viewer.display_qimage("B")
    viewer.grab()
    for mode in ("R", "G", "B", "A", "Luma", "RGB"):
        viewer.set_channel(mode)
        viewer.display_qimage("B")
    assert viewer.conversion_count == 1

    viewer.set_display_transform(test_transform)
    viewer.display_qimage("B")
    assert viewer.conversion_count == 2
    viewer.set_display_transform("srgb")
    viewer.display_qimage("B")
    assert viewer.conversion_count == 2                           # the cached sRGB entry is reused

    fresh = raw.copy()                                            # equal values, a new identity
    viewer.set_images(output=fresh)
    viewer.display_qimage("B")
    assert viewer.conversion_count == 3

    other = np.full((2, 2, 4), (0.1, 0.2, 0.3, 1.0), dtype=np.float32)
    viewer.set_images(source=other, output=fresh)
    viewer.display_qimage("A")
    assert viewer.conversion_count == 4
    viewer.display_qimage("B")
    assert viewer.conversion_count == 4                           # B is still cached, separate from A
    viewer.set_channel("R")
    viewer.display_qimage("A")
    viewer.set_channel("RGB")
    assert viewer.conversion_count == 4

    viewer.set_images(output=fresh)                               # A becomes None: its entries are dropped
    assert viewer.display_qimage("A") is None
    assert viewer.conversion_count == 4
    viewer.display_qimage("B")
    assert viewer.conversion_count == 4                           # B survives


def test_none_empty_and_differing_dimensions_safe(qapp):
    """None/empty sides are inert everywhere; differing dimensions fit independently; bad shapes raise."""
    viewer = InspectViewer()
    viewer.resize(64, 64)
    viewer.show()
    for side in ("A", "B"):
        assert viewer.display_qimage(side) is None
        assert viewer.image_rect(side) is None
        assert viewer.image_to_widget(side, 0, 0) is None
        assert viewer.widget_to_image(side, QPointF(10, 10)) is None
    viewer.grab()                                                 # painting with nothing is safe

    viewer.set_images(source=np.zeros((0, 0, 4), dtype=np.float32),
                      output=np.full((5, 4, 4), (0.0, 0.0, 1.0, 1.0), dtype=np.float32))
    assert viewer.display_qimage("A") is None                     # (0, 0, 4) counts as None
    assert viewer.image_rect("A") is None
    image = viewer.display_qimage("B")
    assert image is not None and (image.width(), image.height()) == (4, 5)

    viewer.set_images(source=np.full((3, 2, 4), (1.0, 0.0, 0.0, 1.0), dtype=np.float32))
    assert viewer.display_qimage("B") is None                     # source-only works
    assert viewer.display_qimage("A").width() == 2

    viewer.set_images(source=np.full((2, 3, 4), (1.0, 0.0, 0.0, 1.0), dtype=np.float32),
                      output=np.full((5, 4, 4), (0.0, 0.0, 1.0, 1.0), dtype=np.float32))
    rect_a = viewer.image_rect("A")
    rect_b = viewer.image_rect("B")
    assert rect_a.width() / rect_a.height() == pytest.approx(3 / 2)
    assert rect_b.width() / rect_b.height() == pytest.approx(4 / 5)

    for bad in (np.zeros((2, 2, 3)), np.zeros((2, 2)), np.zeros((2, 2, 4, 1))):
        with pytest.raises(ValueError):
            viewer.set_images(source=bad)

    viewer.resize(100, 50)                                        # geometry follows the resize, no stale rects
    rect_a = viewer.image_rect("A")
    assert rect_a.width() / rect_a.height() == pytest.approx(3 / 2)
    assert rect_a.height() <= 50


def test_widget_has_no_evaluator_calls_or_timers_or_threads(qapp, monkeypatch, test_transform):
    """Every control paints without any graph work, and the module never creates timers, threads or pools."""
    import fractalchemy.compositor.evaluate as evaluate_module
    from pathlib import Path

    from PySide6.QtCore import QThreadPool, QThread, QTimer
    from fractalchemy.ui.compositor import inspect as inspect_module

    def boom(*_args, **_kwargs):
        raise AssertionError("the inspect widget must not run graph work")

    for name in dir(evaluate_module):
        if not name.startswith("_"):
            monkeypatch.setattr(evaluate_module, name, boom)

    viewer = InspectViewer()
    viewer.resize(64, 64)
    viewer.show()
    viewer.set_images(source=np.full((2, 3, 4), (1.0, 0.0, 0.0, 1.0), dtype=np.float32),
                      output=np.full((3, 2, 4), (0.0, 0.0, 1.0, 1.0), dtype=np.float32))
    for mode in ("RGB", "R", "G", "B", "A", "Luma"):
        viewer.set_channel(mode)
    for side in ("A", "B"):
        viewer.set_ab(side)
        viewer.display_qimage(side)
    viewer.set_zoom_mode("100%")
    viewer.set_zoom_mode("fit")
    viewer.set_pan(3, 4)
    viewer.pan(-1, -2)
    viewer.set_pan(0, 0)
    viewer.set_display_transform(test_transform)
    viewer.set_display_transform("srgb")
    mouse_move(viewer, QPointF(10, 10))
    viewer.grab()
    qapp.processEvents()

    assert not viewer.findChildren(QTimer)
    assert not viewer.findChildren(QThread)
    assert not viewer.findChildren(QThreadPool)
    source_text = Path(inspect_module.__file__).read_text()
    assert "fractalchemy.compositor.evaluate" not in source_text
    assert "QTimer" not in source_text


# --- WP7-3: the inspect pixel readout --------------------------------------------------------------------------------
def test_readout_maps_floor_pixels_in_fit_and_100_percent_with_pan(qapp):
    """Readout mapping follows the pinned floor rule in both zoom modes, with pan and resize; outside is exact."""
    viewer = InspectViewer()
    viewer.resize(200, 100)
    raw = np.arange(4 * 4 * 4, dtype=np.float32).reshape(4, 4, 4) / 64.0
    viewer.set_images(output=raw)
    assert viewer.image_rect("B") == QRectF(50, 0, 100, 100)

    # fit: every pixel centre maps to its widget point and back
    for y in range(4):
        for x in range(4):
            centre = viewer.image_to_widget("B", x, y)
            assert centre == QPointF(50 + (x + 0.5) * 25, (y + 0.5) * 25)
            assert viewer.widget_to_image("B", centre) == (x, y)

    # corners and the floor rule at the boundaries
    assert viewer.widget_to_image("B", QPointF(50.0, 0.0)) == (0, 0)
    assert viewer.widget_to_image("B", QPointF(149.999, 99.999)) == (3, 3)
    assert viewer.widget_to_image("B", QPointF(75.0, 10.0)) == (1, 0)          # x = 1.0 floors to pixel 1
    assert viewer.widget_to_image("B", QPointF(150.0, 10.0)) is None           # x = 4.0 is outside
    assert viewer.widget_to_image("B", QPointF(49.9, 10.0)) is None

    # 100% with pan (10, 5)
    viewer.set_zoom_mode("100%")
    viewer.set_pan(10, 5)
    assert viewer.widget_to_image("B", QPointF(10.5, 5.5)) == (0, 0)
    assert viewer.widget_to_image("B", QPointF(12.9, 8.9)) == (2, 3)
    assert viewer.widget_to_image("B", QPointF(9.5, 5.5)) is None

    # negative pan and a resize recompute
    viewer.set_pan(-10, -5)
    assert viewer.widget_to_image("B", QPointF(-9.5, -4.5)) == (0, 0)
    assert viewer.widget_to_image("B", QPointF(-10.1, -4.5)) is None
    viewer.set_pan(0, 0)
    viewer.set_zoom_mode("fit")
    viewer.resize(100, 200)
    assert viewer.image_rect("B") == QRectF(0, 50, 100, 100)
    assert viewer.widget_to_image("B", QPointF(12.5, 62.5)) == (0, 0)

    # outside the active image the readout fields are exactly None
    readout = viewer.pixel_readout(QPointF(500, 500))
    assert readout["inside"] is False
    for key in ("x", "y", "linear", "display", "luma_linear", "display_luma"):
        assert readout[key] is None
    assert readout["side"] == "B" and readout["label"] == "B (Output)"
    assert readout["channel"] == "RGB"
    assert "outside" in readout["text"]
    assert viewer.readout_text(QPointF(500, 500)) == readout["text"]


def test_readout_linear_hdr_display_transform_and_luma(qapp, test_transform):
    """Linear values stay unclipped HDR; display/display_luma follow the selected transform; luma order is pinned."""
    viewer = InspectViewer()
    viewer.resize(200, 100)
    raw = np.zeros((2, 2, 4), dtype=np.float32)
    raw[0, 0] = (2.5, 0.25, 0.1, 0.5)
    viewer.set_images(output=raw)
    pos = viewer.image_to_widget("B", 0, 0)

    readout = viewer.pixel_readout(pos)
    assert readout["inside"] is True and (readout["x"], readout["y"]) == (0, 0)
    np.testing.assert_allclose(readout["linear"], (2.5, 0.25, 0.1, 0.5), atol=1e-6)     # HDR unclipped
    reference = apply_display_transform(raw, "srgb")[0, 0]
    expected_display = (float(reference[0]), float(reference[1]), float(reference[2]), 0.5)
    np.testing.assert_allclose(readout["display"], expected_display, atol=1e-6)
    luma = 0.2126 * 2.5 + 0.7152 * 0.25 + 0.0722 * 0.1
    assert abs(readout["luma_linear"] - luma) < 1e-6
    grey = np.array([[[luma, luma, luma, 1.0]]], dtype=np.float32)
    expected_luma = float(apply_display_transform(grey, "srgb")[0, 0, 0])
    assert abs(readout["display_luma"] - expected_luma) < 1e-6
    # not Rec.709 of the display RGB — in this HDR case the two clearly differ
    wrong = 0.2126 * expected_display[0] + 0.7152 * expected_display[1] + 0.0722 * expected_display[2]
    assert abs(readout["display_luma"] - wrong) > 1e-3

    # switching the transform updates display/display_luma while the raw values stay
    viewer.set_display_transform(test_transform)
    inverted = viewer.pixel_readout(pos)
    assert inverted["linear"] == readout["linear"]
    assert abs(inverted["luma_linear"] - readout["luma_linear"]) < 1e-12
    inv_reference = apply_display_transform(raw, test_transform)[0, 0]
    assert abs(inverted["display"][0] - float(inv_reference[0])) < 1e-6
    inv_grey = np.array([[[luma, luma, luma, 1.0]]], dtype=np.float32)
    assert abs(inverted["display_luma"] - float(apply_display_transform(inv_grey, test_transform)[0, 0, 0])) < 1e-6

    # and back: the readout is fresh, never a stale cached conversion
    viewer.set_display_transform("srgb")
    assert viewer.pixel_readout(pos)["display"] == readout["display"]


def test_readout_channels_alpha_and_text_contract(qapp):
    """Every channel mode echoes in `channel` and adds its value to the text; raw/display RGBA never change."""
    viewer = InspectViewer()
    viewer.resize(200, 100)
    raw = np.zeros((2, 2, 4), dtype=np.float32)
    raw[0, 1] = (0.8, 0.4, 0.2, 0.6)
    viewer.set_images(output=raw)
    pos = viewer.image_to_widget("B", 1, 0)

    base = viewer.pixel_readout(pos)
    assert set(base) == {"inside", "side", "x", "y", "label", "linear", "display", "luma_linear",
                         "display_luma", "channel", "text"}
    assert base["channel"] == "RGB" and base["label"] == "B (Output)"
    assert "x=" in base["text"] and "y=" in base["text"]
    assert "linear RGBA:" in base["text"] and "display RGBA:" in base["text"]
    for value in (*base["linear"], *base["display"]):
        assert f"{value:.6g}" in base["text"]

    for mode in ("A", "R", "G", "B", "Luma"):
        viewer.set_channel(mode)
        readout = viewer.pixel_readout(pos)
        assert readout["channel"] == mode
        assert readout["linear"] == base["linear"]                 # the channel never alters the raw values
        assert readout["display"] == base["display"]
        if mode == "Luma":
            assert f"channel Luma: {readout['display_luma']:.6g}" in readout["text"]
        elif mode == "A":
            assert f"channel A: {readout['display'][3]:.6g}" in readout["text"]
        else:
            index = ("R", "G", "B").index(mode)
            assert f"channel {mode}: {readout['display'][index]:.6g}" in readout["text"]
    viewer.set_channel("RGB")
    assert "channel RGB" in viewer.pixel_readout(pos)["text"]
    assert viewer.readout_text(pos) == viewer.pixel_readout(pos)["text"]

    outside = viewer.pixel_readout(QPointF(-20, -20))              # negative positions are safe
    assert outside["inside"] is False and "outside" in outside["text"]


def test_readout_ab_labels_source_output_switch_and_image_updates(qapp, test_transform, monkeypatch):
    """A/B labels and raw values follow the active side; array and transform updates refresh the next readout."""
    import fractalchemy.compositor.evaluate as evaluate_module
    from PySide6.QtCore import QThreadPool, QThread, QTimer

    def boom(*_args, **_kwargs):
        raise AssertionError("the readout must not run graph work")

    for name in dir(evaluate_module):
        if not name.startswith("_"):
            monkeypatch.setattr(evaluate_module, name, boom)

    viewer = InspectViewer()
    viewer.resize(200, 100)
    red = np.full((2, 3, 4), (1.0, 0.0, 0.0, 1.0), dtype=np.float32)
    distinct = np.arange(4 * 4 * 4, dtype=np.float32).reshape(4, 4, 4) / 100.0
    viewer.set_images(source=red, output=distinct)

    assert viewer.pixel_readout(viewer.image_to_widget("B", 0, 0))["label"] == "B (Output)"
    viewer.set_ab("A")
    assert viewer.pixel_readout(viewer.image_to_widget("A", 0, 0))["label"] == "A (Source)"
    readout_a = viewer.pixel_readout(viewer.image_to_widget("A", 1, 1))
    assert readout_a["side"] == "A" and readout_a["label"] == "A (Source)"
    np.testing.assert_allclose(readout_a["linear"], (1.0, 0.0, 0.0, 1.0), atol=1e-6)
    viewer.set_ab("B")
    readout_b = viewer.pixel_readout(viewer.image_to_widget("B", 0, 0))
    assert readout_b["side"] == "B" and readout_b["label"] == "B (Output)"
    np.testing.assert_allclose(readout_b["linear"], (0.0, 0.01, 0.02, 0.03), atol=1e-6)

    # new arrays while hovering refresh on the next readout
    viewer.set_images(source=red, output=np.full((4, 4, 4), (0.5, 0.25, 0.125, 1.0), dtype=np.float32))
    np.testing.assert_allclose(viewer.pixel_readout(viewer.image_to_widget("B", 0, 0))["linear"],
                               (0.5, 0.25, 0.125, 1.0), atol=1e-6)

    # a transform update refreshes the display values
    viewer.set_display_transform(test_transform)
    assert abs(viewer.pixel_readout(viewer.image_to_widget("B", 0, 0))["display"][0] - 0.5) < 1e-6
    viewer.set_display_transform("srgb")

    assert not viewer.findChildren(QTimer)
    assert not viewer.findChildren(QThread)
    assert not viewer.findChildren(QThreadPool)


def test_readout_logical_coordinates_hidpi_and_no_quantisation(qapp, monkeypatch):
    """The mapping contract lives in logical coordinates; a doubled DPR changes nothing; HDR stays unquantised."""
    viewer = InspectViewer()
    viewer.resize(200, 100)
    raw = np.zeros((4, 4, 4), dtype=np.float32)
    raw[1, 2] = (2.5, 0.0, 0.0, 1.0)
    viewer.set_images(output=raw)

    rect = viewer.image_rect("B")
    centre = viewer.image_to_widget("B", 2, 1)
    mapped = viewer.widget_to_image("B", QPointF(112.5, 37.5))
    assert rect == QRectF(50, 0, 100, 100)
    assert centre == QPointF(112.5, 37.5)
    assert mapped == (2, 1)
    # fractional points obey the floor rule
    assert viewer.widget_to_image("B", QPointF(112.4, 37.4)) == (2, 1)
    assert viewer.widget_to_image("B", QPointF(125.0, 37.5)) == (3, 1)            # the boundary floors onward
    assert viewer.widget_to_image("B", QPointF(49.9, 37.5)) is None

    # a doubled device pixel ratio changes nothing in the logical-coordinate contract
    monkeypatch.setattr(viewer, "devicePixelRatioF", lambda: 2.0)
    assert viewer.image_rect("B") == rect
    assert viewer.image_to_widget("B", 2, 1) == centre
    assert viewer.widget_to_image("B", QPointF(112.5, 37.5)) == mapped

    # the HDR value stays unquantised in the linear readout
    readout = viewer.pixel_readout(centre)
    assert readout["linear"][0] == pytest.approx(2.5, abs=1e-6)
    assert "2.5" in readout["text"]


# --- WP7-4: window integration ---------------------------------------------------------------------------------------
def _counting_runner(window):
    """Wrap the window's job runner with a call counter; returns the call list."""
    calls = []
    real_runner = window._job_runner

    def counting_runner(*args, **kwargs):
        calls.append((args, kwargs))
        return real_runner(*args, **kwargs)

    window._job_runner = counting_runner
    return calls


def _spy_timer_starts(window):
    """Record every `window._timer.start` call; returns the list."""
    starts = []
    real_start = window._timer.start

    def spy_start(*args, **kwargs):
        starts.append((args, kwargs))
        return real_start(*args, **kwargs)

    window._timer.start = spy_start
    return starts


def test_inspect_action_opens_viewer_with_source_and_active_output_raw(test_transform, compositor_window, tmp_path,
                                                                       qapp):
    """The action shows a floating dialog whose A/B sides are the stored raw source and active composite."""
    window, _settings = compositor_window
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255), size=(6, 4)))
    assert window.wait_for_evaluation(5.0)
    raw_source = window.image.pixels
    active = window.active_viewer()
    raw_output = window._composites[active.id].copy()
    window.set_display_transform(test_transform)
    calls = _counting_runner(window)
    graph_before = window.document.graph.to_dict()
    undo_before = window.document.can_undo

    assert window.inspect_dialog is None and window.inspect_viewer is None
    window.inspect_action.trigger()
    qapp.processEvents()
    assert window.inspect_dialog is not None and window.inspect_viewer is not None
    assert window.inspect_dialog.parent() is window
    assert not window.inspect_dialog.isModal()
    assert window.inspect_action.isChecked()
    assert window.inspect_dialog.isVisible() and window.inspect_viewer.isVisible()
    viewer = window.inspect_viewer
    assert viewer.active_side == "B"
    np.testing.assert_array_equal(_qimage_rgba(viewer.display_qimage("A")),
                                  _qimage_rgba(rgba_to_qimage(to_display_rgba8(raw_source, test_transform))))
    np.testing.assert_array_equal(_qimage_rgba(viewer.display_qimage("B")),
                                  _qimage_rgba(rgba_to_qimage(to_display_rgba8(raw_output, test_transform))))
    assert calls == []
    assert window.document.graph.to_dict() == graph_before
    assert window.document.can_undo == undo_before

    window.inspect_action.trigger()                        # the second trigger hides …
    assert not window.inspect_dialog.isVisible()
    assert not window.inspect_action.isChecked()
    window.inspect_action.trigger()                        # … and the third shows the same viewer instance
    assert window.inspect_dialog.isVisible()
    assert window.inspect_action.isChecked()
    assert window.inspect_viewer is viewer


def test_inspect_updates_on_active_viewer_transform_result_source_change_and_undo_without_eval(test_transform,
                                                                                                compositor_window,
                                                                                                tmp_path, qapp):
    """Viewer switches, transform changes and source/undo updates all route from stored raw arrays, no jobs."""
    window, _settings = compositor_window
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255), size=(8, 8)))
    assert window.wait_for_evaluation(5.0)
    graph = window.document.graph
    first_viewer = window.active_viewer()
    # a second Output of different dimensions, fed through a Resize (source-kind nodes conform to the source domain)
    resizer = window.document.add_node("resize", 480, 300, {"width": 6, "height": 4})
    second = window.document.add_viewer(480, 560)
    window.document.connect(graph.input_node().id, resizer.id)
    window.document.connect(resizer.id, second.id)
    window._active_viewer_id = None
    assert window.wait_for_evaluation(5.0)
    raw_first = window._composites[first_viewer.id].copy()
    raw_second = window._composites[second.id].copy()
    assert raw_first.shape[:2] != raw_second.shape[:2]
    assert raw_second.shape[:2] == (4, 6)

    window.show_inspect_viewer()
    viewer = window.inspect_viewer
    calls = _counting_runner(window)
    starts = _spy_timer_starts(window)

    # switching the active viewer changes B to that stored raw composite, with no job
    window.canvas.select(second.id)
    qapp.processEvents()
    assert window.active_viewer().id == second.id
    np.testing.assert_array_equal(viewer._images["B"], raw_second)
    assert calls == [] and starts == []

    # a transform change updates both display images from the stored raw arrays, with no job
    window.set_display_transform(test_transform)
    np.testing.assert_array_equal(_qimage_rgba(viewer.display_qimage("A")),
                                  _qimage_rgba(rgba_to_qimage(to_display_rgba8(window.image.pixels, test_transform))))
    np.testing.assert_array_equal(_qimage_rgba(viewer.display_qimage("B")),
                                  _qimage_rgba(rgba_to_qimage(to_display_rgba8(raw_second, test_transform))))
    assert calls == [] and starts == []

    # an edit applies a new result: B follows the newest stored raw
    exposure = window.document.add_node("exposure", 160, 300, {"gain": 2.5})
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, first_viewer.id)
    assert window.wait_for_evaluation(5.0)
    np.testing.assert_array_equal(viewer._images["B"], window._composites[second.id])

    # undo and redo update B from the stored raw arrays
    window.document.begin_gesture()
    window.document.set_param(exposure.id, "gain", 1.5)
    window.document.end_gesture()
    assert window.wait_for_evaluation(5.0)
    window.undo_action.trigger()
    assert window.wait_for_evaluation(5.0)
    np.testing.assert_array_equal(viewer._images["B"], window._composites[second.id])
    window.redo_action.trigger()
    assert window.wait_for_evaluation(5.0)
    np.testing.assert_array_equal(viewer._images["B"], window._composites[second.id])

    # a source change updates A immediately and B after the evaluation
    window.open_with_path(_png8(tmp_path / "other.png", (64, 128, 128, 255), size=(5, 5)))
    assert window.wait_for_evaluation(5.0)
    np.testing.assert_array_equal(viewer._images["A"], window.image.pixels)
    np.testing.assert_array_equal(viewer._images["B"], window._composites[window.active_viewer().id])
    # the job-free contract was pinned above: viewer switch and transform change recorded no calls/starts,
    # while the edit, undo/redo and source change above are ordinary evaluation interactions


def test_inspect_empty_unwired_and_no_composite_states(compositor_window, tmp_path, qapp):
    """Without a source or composite the viewer shows safe empty states; an unwired Output clears B."""
    window, _settings = compositor_window
    window.show_inspect_viewer()
    viewer = window.inspect_viewer
    assert viewer.display_qimage("A") is None
    assert viewer.display_qimage("B") is None
    assert viewer.image_rect("A") is None and viewer.image_rect("B") is None
    assert viewer.pixel_readout(QPointF(10, 10))["inside"] is False
    viewer.set_channel("Luma")                             # controls are safe on None
    viewer.set_ab("A")
    viewer.set_pan(3, 4)
    viewer.grab()
    viewer.set_ab("B")
    viewer.set_channel("RGB")
    viewer.set_pan(0, 0)

    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert window.wait_for_evaluation(5.0)
    assert viewer.display_qimage("A") is not None
    assert viewer.display_qimage("B") is not None

    window.canvas.clear_selection()                        # nothing selected → an unwired Output
    window.add_viewer()
    qapp.processEvents()
    active = window.active_viewer()
    assert window._composites.get(active.id) is None
    assert viewer.display_qimage("B") is None
    assert viewer.display_qimage("A") is not None


def test_inspect_interactions_never_evaluate_start_timers_or_edit_graph(compositor_window, tmp_path, qapp):
    """Every inspect control is inert: no jobs, no timer starts, no graph/undo changes."""
    from PySide6.QtCore import QThread, QTimer

    window, _settings = compositor_window
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert window.wait_for_evaluation(5.0)
    window.show_inspect_viewer()
    calls = _counting_runner(window)
    starts = _spy_timer_starts(window)
    graph_before = window.document.graph.to_dict()
    undo_before = (window.document.can_undo, window.document.can_redo)

    viewer = window.inspect_viewer
    viewer.resize(200, 120)
    viewer.set_zoom_mode("100%")
    viewer.set_zoom_mode("fit")
    viewer.set_pan(5, 6)
    viewer.pan(-2, -3)
    viewer.set_pan(0, 0)
    for mode in ("R", "G", "B", "A", "Luma", "RGB"):
        viewer.set_channel(mode)
    for side in ("A", "B"):
        viewer.set_ab(side)
    viewer.pixel_readout(QPointF(100, 60))
    viewer.readout_text(QPointF(-5, -5))
    viewer.grab()
    mouse_move(viewer, QPointF(100, 60))
    qapp.processEvents()

    assert calls == [] and starts == []
    assert window.document.graph.to_dict() == graph_before
    assert (window.document.can_undo, window.document.can_redo) == undo_before
    assert not viewer.findChildren(QTimer)
    assert not viewer.findChildren(QThread)

    # closing the inspect viewer alone leaves the normal evaluation features working
    window.hide_inspect_viewer()
    exposure = window.document.add_node("exposure", 160, 80, {"gain": 2.5})
    graph = window.document.graph
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    assert window.wait_for_evaluation(5.0)
    assert calls                                          # the regular evaluation path still runs


def test_inspect_async_stale_result_not_applied_and_raw_arrays_stable(compositor_window, tmp_path, qapp):
    """A superseded job's result is ignored; evicting the window's cache does not disturb the viewer's raw arrays."""
    from tests.test_compositor_async import _WP5BlockingRunner

    window, _settings = compositor_window
    state = _WP5BlockingRunner()
    window._job_runner = state.runner
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    wait_until(lambda: bool(state.started))
    window.show_inspect_viewer()
    viewer = window.inspect_viewer

    # a second request supersedes the blocked first one; the stale result must be ignored
    exposure = window.document.add_node("exposure", 160, 80, {"gain": 2.5})
    graph = window.document.graph
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    wait_until(lambda: len(state.started) > 1)
    state.cancels[0]()
    state.releases[0].set()
    state.releases[1].set()
    assert window.wait_for_evaluation(5.0)

    active = window.active_viewer()
    newest = window._composites[active.id]
    np.testing.assert_array_equal(viewer._images["B"], newest)
    np.testing.assert_allclose(viewer.pixel_readout(viewer.image_to_widget("B", 0, 0))["linear"],
                               newest[0, 0], atol=1e-6)

    # evicting the window's cache leaves the viewer's stored raw arrays intact, with no extra evaluation
    calls = len(state.calls)
    window.cache.clear()
    np.testing.assert_array_equal(viewer._images["B"], newest)
    window.hide_inspect_viewer()
    window.show_inspect_viewer()
    assert len(state.calls) == calls
    np.testing.assert_array_equal(viewer._images["B"], newest)

    # evicting the stored composites leaves the viewer's own references untouched
    window._composites = {}
    np.testing.assert_array_equal(viewer._images["B"], newest)
    np.testing.assert_allclose(viewer.pixel_readout(viewer.image_to_widget("B", 0, 0))["linear"],
                               newest[0, 0], atol=1e-6)


def test_closing_or_hiding_compositor_cleans_inspect_child_and_no_orphans(qapp, tmp_path, compositor_leak_guard):
    """Top-level close and parented hide both clean the dialog; state is saved and reopening works."""
    from PySide6.QtWidgets import QApplication, QDialog, QWidget

    from fractalchemy.compositor.io import load_display_transform

    settings = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    window = CompositorWindow(settings=settings)
    window.show()
    compositor_leak_guard.register(window)
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert window.wait_for_evaluation(5.0)
    window.show_inspect_viewer()
    assert window.inspect_dialog.isVisible()

    def visible_inspect_dialogs():
        return [widget for widget in QApplication.topLevelWidgets()
                if isinstance(widget, QDialog) and widget.isVisible()]

    # the top-level close takes the dialog with it and still saves state
    window.close()
    assert not window.inspect_dialog.isVisible()
    assert not visible_inspect_dialogs()
    settings.sync()
    fresh = QSettings(str(tmp_path / "compositor.ini"), QSettings.Format.IniFormat)
    assert load_display_transform(fresh) == "srgb"
    compositor_leak_guard.assert_clean(window)

    # the parented hide cleans the dialog before the early return
    parent = QWidget()
    child = CompositorWindow(parent)
    compositor_leak_guard.register(child)
    child.show()
    child.open_with_path(_png8(tmp_path / "source2.png", (100, 100, 100, 255)))
    assert child.wait_for_evaluation(5.0)
    child.show_inspect_viewer()
    assert child.inspect_dialog.isVisible()
    child.close()
    assert not child.isVisible()                           # a parented window hides rather than closes
    assert not child.inspect_dialog.isVisible()
    assert not visible_inspect_dialogs()

    # reopening the window creates a working viewer
    child.bring_to_front()
    child.show_inspect_viewer()
    qapp.processEvents()
    assert child.inspect_dialog.isVisible()
    assert child.inspect_viewer.display_qimage("B") is not None


def test_transform_change_updates_open_inspect_viewer_no_eval(test_transform, compositor_window, tmp_path, qapp):
    """Changing the selector with the viewer open re-converts both sides from the stored raw arrays."""
    window, _settings = compositor_window
    window.open_with_path(_png8(tmp_path / "source.png", (128, 128, 128, 255)))
    assert window.wait_for_evaluation(5.0)
    window.show_inspect_viewer()
    viewer = window.inspect_viewer
    calls = _counting_runner(window)
    starts = _spy_timer_starts(window)

    combo = window.display_transform_combo
    combo.setCurrentIndex(combo.findData(test_transform))
    qapp.processEvents()

    assert window.display_transform == test_transform
    raw_a = window.image.pixels
    raw_b = window._composites[window.active_viewer().id]
    np.testing.assert_array_equal(_qimage_rgba(viewer.display_qimage("A")),
                                  _qimage_rgba(rgba_to_qimage(to_display_rgba8(raw_a, test_transform))))
    np.testing.assert_array_equal(_qimage_rgba(viewer.display_qimage("B")),
                                  _qimage_rgba(rgba_to_qimage(to_display_rgba8(raw_b, test_transform))))
    assert calls == [] and starts == []
