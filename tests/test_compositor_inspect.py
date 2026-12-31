"""WP7 inspect-viewer tests: the shared display-transform selector and its viewer/LDR-export wiring (WP7-1)."""

import numpy as np
from PySide6.QtCore import QSettings

from fractalchemy.compositor.colour import (display_transform_ids, display_transform_label, to_display_rgba8,
                                            to_display_uint16)
from fractalchemy.compositor.io import (DISPLAY_TRANSFORM_KEY, GRAPHS_KEY, PRESETS_KEY, load_display_transform,
                                        save_display_transform)
from fractalchemy.render.output import SaveOptions, format_for_path
from fractalchemy.solid.hdri import read_exr_planes
from fractalchemy.ui.compositor import CompositorWindow
from fractalchemy.widgets.images import rgba_to_qimage
from tests.conftest import wait_until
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
    assert window.wait_for_evaluation()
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
    assert third.wait_for_evaluation()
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
    assert window.wait_for_evaluation()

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
    assert window.wait_for_evaluation()
    exposure = window.document.add_node("exposure", 160, 80, {"gain": 2.5})
    graph = window.document.graph
    window.document.connect(graph.input_node().id, exposure.id)
    window.document.connect(exposure.id, graph.viewer_node().id)
    assert window.wait_for_evaluation()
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
